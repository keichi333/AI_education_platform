"""Course persistence. Callers finish all model work before entering these methods."""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

import aiosqlite

from app.domain.dag import (
    compute_course_progress,
    compute_path_annotations,
    topological_order,
)
from app.domain.models import (
    Course,
    CoursePublic,
    KPState,
    KPStatePublic,
    LearnerProfile,
    LearningModule,
    MasteryPathPublic,
    Model,
    QuizCardPublic,
    SelectKpResponse,
    SessionPublic,
)
from app.domain.policy import select_next_kp
from app.storage.database import connect_database, short_transaction


class CourseSummary(Model):
    course_id: str
    path_id: str | None
    session_id: str | None
    title: str
    learning_goal: str
    status: Literal["ready", "failed", "parsing"]
    path_progress_pct: float
    updated_at: str


class IngestResponse(Model):
    course: CoursePublic
    mastery_path: MasteryPathPublic
    session: SessionPublic
    kp_states: list[KPStatePublic]
    path_progress_pct: float
    course_completed: bool
    all_remaining_deferred: bool


class PathSnapshot(IngestResponse):
    active_quiz: QuizCardPublic | None


class MissingPath(LookupError):
    pass


class SelectionConflict(ValueError):
    pass


@dataclass
class _Path:
    path: MasteryPathPublic
    session: SessionPublic
    states: dict[str, KPState]

    def selection(self) -> SelectKpResponse:
        modules = self.path.modules
        active, current = self.session.active_kp_id, self.path.current_kp_id
        labels = compute_path_annotations(modules, self.states, active, current)
        pct, complete, deferred = compute_course_progress(modules, self.states)
        return SelectKpResponse(
            path_id=self.path.id,
            current_kp_id=current,
            active_kp_id=active,
            session=self.session,
            kp_states=[self.states[k].to_public(label) for k, label in labels.items()],
            path_progress_pct=pct,
            course_completed=complete,
            all_remaining_deferred=deferred,
        )

    def public(self, course: CoursePublic) -> IngestResponse:
        snapshot = self.selection()
        return IngestResponse(
            course=course,
            mastery_path=self.path,
            session=self.session,
            kp_states=snapshot.kp_states,
            path_progress_pct=snapshot.path_progress_pct,
            course_completed=snapshot.course_completed,
            all_remaining_deferred=snapshot.all_remaining_deferred,
        )


async def _one(conn, sql, *params):
    async with conn.execute(sql, params) as cursor:
        return await cursor.fetchone()


async def _load_path(conn, path_id: str) -> _Path:
    row = await _one(conn, "SELECT * FROM mastery_paths WHERE id=?", path_id)
    if row is None:
        raise MissingPath("学习路径不存在")
    path = MasteryPathPublic(
        id=row["id"],
        course_id=row["course_id"],
        title=row["title"],
        modules=json.loads(row["modules_json"]),
        current_kp_id=row["current_kp_id"],
        revision=row["revision"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )
    session = await _one(
        conn,
        """SELECT id,path_id,mode,interaction_state,active_kp_id,created_at,updated_at,
        COALESCE(json_extract(learner_profile_json,'$.learner_level'),'beginner') AS learner_level
        FROM sessions WHERE path_id=? ORDER BY updated_at DESC,id LIMIT 1""",
        path_id,
    )
    if session is None:
        raise MissingPath("学习会话不存在")
    states = {}
    rows = await conn.execute_fetchall(
        "SELECT * FROM kp_states WHERE path_id=?", (path_id,)
    )
    for row in rows:
        fields = {k: v for k, v in dict(row).items() if k in KPState.model_fields}
        state = KPState(
            **fields,
            active_misconceptions=json.loads(row["active_misconceptions_json"]),
            retention=json.loads(row["retention_json"]),
        )
        states[state.kp_id] = state
    return _Path(path, SessionPublic(**dict(session)), states)


async def _active_quiz(conn, session_id: str) -> QuizCardPublic | None:
    row = await _one(
        conn,
        """SELECT id AS quiz_id,kp_id,message_id,assessment_kind,question_type,
        prompt_md,options_json,status,assistance_used,hint_text,user_answer
        FROM quiz_interactions WHERE session_id=? AND thread_id='main'
        AND status IN ('awaiting_input','grading')""",
        session_id,
    )
    if row is None:
        return None
    data = dict(row)
    data["options"] = json.loads(data.pop("options_json"))
    return QuizCardPublic(**data)


class CourseRepository:
    def __init__(self, path: str, memory: aiosqlite.Connection | None = None):
        self.path = path
        self.memory = memory
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def _connection(self):
        if self.memory is not None:
            # An in-memory database lives on one connection, including across requests.
            async with self._lock:
                yield self.memory
        else:
            async with connect_database(self.path) as conn:
                yield conn

    async def save_course(
        self,
        course: Course,
        modules: list[LearningModule] | None = None,
        profile: LearnerProfile | None = None,
    ) -> IngestResponse | None:
        if (course.status == "ready") != bool(modules):
            raise ValueError("Only ready courses may have a path")
        course_values = (
            course.id,
            course.title,
            course.learning_goal,
            course.source_filename,
            course.source_format,
            course.raw_text,
            json.dumps([c.model_dump() for c in course.chunks], ensure_ascii=False),
            course.status,
            course.error_message,
            course.created_at,
            course.updated_at,
        )
        now = course.updated_at
        if modules:
            profile = profile or LearnerProfile()
            ids = topological_order(modules)
            path = MasteryPathPublic(
                id=str(uuid4()),
                course_id=course.id,
                title=course.title,
                modules=modules,
                current_kp_id=ids[0],
                created_at=now,
                updated_at=now,
            )
            session = SessionPublic(
                id=str(uuid4()),
                path_id=path.id,
                active_kp_id=ids[0],
                learner_level=profile.learner_level,
                created_at=now,
                updated_at=now,
            )
            result = _Path(
                path, session, {key: KPState(kp_id=key) for key in ids}
            ).public(course.to_public())
            encoded = json.dumps([m.model_dump() for m in modules], ensure_ascii=False)
        async with self._connection() as conn, short_transaction(conn):
            await conn.execute(
                """INSERT INTO courses(id,title,learning_goal,source_filename,source_format,
                raw_text,chunks_json,status,error_message,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                course_values,
            )
            if not modules:
                return None
            await conn.execute(
                """INSERT INTO mastery_paths(id,course_id,title,modules_json,current_kp_id,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?)""",
                (path.id, course.id, path.title, encoded, ids[0], now, now),
            )
            await conn.executemany(
                "INSERT INTO kp_states(path_id,kp_id,updated_at) VALUES(?,?,?)",
                [(path.id, key, now) for key in ids],
            )
            await conn.execute(
                """INSERT INTO sessions(id,path_id,active_kp_id,created_at,updated_at,learner_profile_json)
                VALUES(?,?,?,?,?,?)""",
                (session.id, path.id, ids[0], now, now, profile.model_dump_json()),
            )
        return result

    async def list_courses(self) -> list[CourseSummary]:
        async with self._connection() as conn:
            rows = await conn.execute_fetchall("""
                SELECT c.id AS course_id,p.id AS path_id,s.id AS session_id,c.title,c.learning_goal,
                    c.status,c.updated_at,COUNT(k.kp_id) AS total,
                    COUNT(CASE WHEN k.learning_stage='mastered' THEN 1 END) AS mastered
                FROM courses c
                LEFT JOIN mastery_paths p ON p.course_id=c.id AND p.revision=(
                    SELECT MAX(revision) FROM mastery_paths WHERE course_id=c.id)
                LEFT JOIN sessions s ON s.id=(SELECT id FROM sessions WHERE path_id=p.id
                    ORDER BY updated_at DESC,id LIMIT 1)
                LEFT JOIN kp_states k ON k.path_id=p.id
                GROUP BY c.id ORDER BY c.updated_at DESC,c.id""")
        summaries = []
        for row in rows:
            fields = dict(row)
            total, mastered = fields.pop("total"), fields.pop("mastered")
            summaries.append(
                CourseSummary(
                    **fields,
                    path_progress_pct=round(mastered / total * 100, 1) if total else 0,
                )
            )
        return summaries

    async def get_path(self, path_id: str) -> PathSnapshot:
        async with self._connection() as conn:
            # One consistent read snapshot, without taking a writer reservation.
            await conn.execute("BEGIN")
            try:
                data = await _load_path(conn, path_id)
                row = await _one(
                    conn,
                    """SELECT id,title,learning_goal,source_filename,source_format,
                    json_array_length(chunks_json) AS chunk_count,status,error_message,created_at,updated_at
                    FROM courses WHERE id=?""",
                    data.path.course_id,
                )
                quiz = await _active_quiz(conn, data.session.id)
            finally:
                await conn.rollback()
        snapshot = data.public(CoursePublic(**dict(row)))
        return PathSnapshot(**snapshot.model_dump(), active_quiz=quiz)

    async def select_kp(
        self, path_id: str, kp_id: str, action: str
    ) -> SelectKpResponse:
        async with self._connection() as conn, short_transaction(conn):
            data = await _load_path(conn, path_id)
            if kp_id not in data.states:
                raise MissingPath("知识点不属于该路径")
            if data.session.interaction_state in ("generating", "grading"):
                raise SelectionConflict("当前会话正在生成或判题，请稍后重试。")
            state = data.states[kp_id]
            path = data.path
            now = datetime.now(UTC).isoformat()
            if action == "focus":
                labels = compute_path_annotations(
                    path.modules, data.states, None, path.current_kp_id
                )
                if (
                    labels[kp_id] == "blocked_by_prereq"
                    and state.learning_stage == "not_started"
                ):
                    raise SelectionConflict("请先完成前置知识点。")
            else:
                defer = action == "defer"
                if state.deferred != defer:
                    state.deferred = defer
                    state.state_version += 1
                    await conn.execute(
                        """UPDATE kp_states SET deferred=?,state_version=?,updated_at=?
                        WHERE path_id=? AND kp_id=?""",
                        (defer, state.state_version, now, path_id, kp_id),
                    )
                if defer or path.current_kp_id is None:
                    path.current_kp_id = select_next_kp(path.modules, data.states)
                    await conn.execute(
                        "UPDATE mastery_paths SET current_kp_id=?,updated_at=? WHERE id=?",
                        (path.current_kp_id, now, path_id),
                    )
            data.session.active_kp_id = (
                path.current_kp_id if action == "defer" else kp_id
            )
            data.session.updated_at = now
            await conn.execute(
                "UPDATE sessions SET active_kp_id=?,updated_at=? WHERE id=?",
                (data.session.active_kp_id, now, data.session.id),
            )
            return data.selection()
