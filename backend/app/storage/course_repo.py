"""Course persistence. Callers finish all model work before entering these methods."""

import json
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
from app.domain.learner_model import build_learner_diagnostics, propagate_dag_priors
from app.domain.models import (
    Course,
    CourseChunkPublic,
    CourseChunksResponse,
    CoursePublic,
    EvidenceType,
    KPState,
    KPStatePublic,
    LearnerProfile,
    LearningModule,
    LearningStage,
    MasteryPathPublic,
    Model,
    QuizCardPublic,
    RetentionState,
    ReviewQueueResponse,
    ReviewStrategyId,
    SelectKpResponse,
    Session,
    SessionPublic,
)
from app.domain.policy import select_next_kp
from app.domain.scheduler import (
    REVIEW_STRATEGY_PRESETS,
    build_review_queue,
    get_review_strategy,
    rescale_desired_retention,
    validate_desired_retention,
)
from app.storage.database import Database, fetch_one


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


class TurnConflict(RuntimeError):
    pass


@dataclass
class _Path:
    path: MasteryPathPublic
    session: SessionPublic
    states: dict[str, KPState]
    profile: LearnerProfile

    @property
    def desired_retention(self) -> float:
        return next(
            (
                s.retention["desired_retention"]
                for s in self.states.values()
                if "desired_retention" in s.retention
            ),
            get_review_strategy(self.profile.review_strategy_id).desired_retention,
        )

    def queue(self, now: datetime) -> ReviewQueueResponse:
        items = build_review_queue(self.path.modules, self.states, now)
        return ReviewQueueResponse(
            path_id=self.path.id,
            desired_retention=self.desired_retention,
            strategy_id=self.profile.review_strategy_id,
            available_strategies=list(REVIEW_STRATEGY_PRESETS.values()),
            due_count=sum(task.is_due for task in items),
            items=items,
        )

    def selection(self, now: datetime | None = None) -> SelectKpResponse:
        now = now or datetime.now(UTC)
        modules = self.path.modules
        active, current = self.session.active_kp_id, self.path.current_kp_id
        labels = compute_path_annotations(modules, self.states, active, current)
        pct, complete, deferred = compute_course_progress(modules, self.states)
        return SelectKpResponse(
            path_id=self.path.id,
            current_kp_id=current,
            active_kp_id=active,
            session=self.session,
            kp_states=[
                self.states[k].to_public(label, now) for k, label in labels.items()
            ],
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


async def load_path(conn, path_id: str, session_id: str | None = None) -> _Path:
    row = await fetch_one(conn, "SELECT * FROM mastery_paths WHERE id=?", path_id)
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
    session = await fetch_one(
        conn,
        """SELECT id,path_id,mode,interaction_state,active_kp_id,created_at,updated_at,remediation_stack_json,
        learner_profile_json
        FROM sessions WHERE path_id=? AND (? IS NULL OR id=?) ORDER BY updated_at DESC,id LIMIT 1""",
        path_id,
        session_id,
        session_id,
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
            cognitive=json.loads(row["cognitive_json"]),
        )
        states[state.kp_id] = state
    fields = dict(session)
    fields["remediation_stack"] = json.loads(fields.pop("remediation_stack_json"))
    profile = LearnerProfile.model_validate_json(fields.pop("learner_profile_json"))
    public = Session(**fields, learner_profile=profile).to_public()
    evidence = await conn.execute_fetchall(
        """SELECT kp_id,thread_id,evidence_type,payload_json FROM learning_evidence
        WHERE session_id=? AND voided=0 AND evidence_type IN
        ('evaluation_record','behavior_signal','dialogue_signal','intervention_log')
        AND (evidence_type!='intervention_log' OR
            CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.event') END='pre_mastered_declared')
        ORDER BY created_at,rowid""",
        (public.id,),
    )
    for event in evidence:
        if (
            event["evidence_type"] == EvidenceType.INTERVENTION_LOG
            and event["kp_id"] in states
        ):
            states[event["kp_id"]].pre_mastered = True
    public.diagnostics = build_learner_diagnostics(
        profile, states, [dict(row) for row in evidence]
    )
    return _Path(path, public, states, profile)


async def _active_quiz(conn, session_id: str) -> QuizCardPublic | None:
    row = await fetch_one(
        conn,
        """SELECT id AS quiz_id,kp_id,message_id,assessment_kind,question_type,
        prompt_md,options_json,status,assistance_used,
        CASE WHEN assistance_used=1 THEN hint_text END AS hint_text,
        CASE WHEN assistance_used=1 THEN hints_given_json ELSE '[]' END AS hints_given_json,user_answer
        FROM quiz_interactions WHERE session_id=? AND thread_id='main'
        AND status IN ('awaiting_input','grading')""",
        session_id,
    )
    if row is None:
        return None
    data = dict(row)
    data["options"] = json.loads(data.pop("options_json"))
    data["hints_given"] = json.loads(data.pop("hints_given_json"))
    return QuizCardPublic(**data)


async def refresh_dag_priors(
    conn: aiosqlite.Connection,
    path: MasteryPathPublic,
    states: dict[str, KPState],
    profile: LearnerProfile,
    now: str,
) -> None:
    changes = propagate_dag_priors(
        path.modules, states, profile.learner_level, datetime.fromisoformat(now)
    )
    if changes:
        await conn.executemany(
            """UPDATE kp_states SET cognitive_json=?, updated_at=?
            WHERE path_id=? AND kp_id=?""",
            [
                (json.dumps(s.cognitive), now, path.id, key)
                for key, s in changes.items()
            ],
        )
        states.update(changes)


class CourseRepository:
    def __init__(self, path: str, memory: aiosqlite.Connection | None = None):
        self.db = Database(path, memory)

    async def save_course(
        self,
        course: Course,
        modules: list[LearningModule] | None = None,
        profile: LearnerProfile | None = None,
        *,
        pre_mastered_kp_ids: set[str] | None = None,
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
            declared = pre_mastered_kp_ids or set()
            if not declared.issubset(ids):
                raise ValueError("已掌握列表含有不属于修订大纲的知识点")
            current = next((key for key in ids if key not in declared), None)
            path = MasteryPathPublic(
                id=str(uuid4()),
                course_id=course.id,
                title=course.title,
                modules=modules,
                current_kp_id=current,
                created_at=now,
                updated_at=now,
            )
            session = Session(
                id=str(uuid4()),
                path_id=path.id,
                active_kp_id=current,
                interaction_state="idle" if current else "completed",
                learner_profile=profile,
                created_at=now,
                updated_at=now,
            ).to_public()
            states = {key: KPState(kp_id=key) for key in ids}
            for key in declared:
                states[key] = KPState(
                    kp_id=key,
                    pre_mastered=True,
                    learning_stage=LearningStage.MASTERED,
                    mastery_score=1.0,
                    qualitative_verified=True,
                )
            session.diagnostics = build_learner_diagnostics(profile, states, [])
            encoded = json.dumps([m.model_dump() for m in modules], ensure_ascii=False)
        async with self.db.write() as conn:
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
                (path.id, course.id, path.title, encoded, current, now, now),
            )
            await conn.executemany(
                """INSERT INTO kp_states(path_id,kp_id,updated_at,learning_stage,mastery_score,
                qualitative_verified) VALUES(?,?,?,?,?,?)""",
                [
                    (
                        path.id,
                        s.kp_id,
                        now,
                        s.learning_stage,
                        s.mastery_score,
                        s.qualitative_verified,
                    )
                    for s in states.values()
                ],
            )
            await conn.execute(
                """INSERT INTO sessions(id,path_id,active_kp_id,interaction_state,created_at,updated_at,learner_profile_json)
                VALUES(?,?,?,?,?,?,?)""",
                (
                    session.id,
                    path.id,
                    current,
                    session.interaction_state,
                    now,
                    now,
                    profile.model_dump_json(exclude_none=True),
                ),
            )
            if declared:
                from app.storage.memory_repo import Evidence, insert_evidence

                await refresh_dag_priors(conn, path, states, profile, now)
                for key in ids:
                    if key in declared:
                        await insert_evidence(
                            conn,
                            Evidence(
                                session_id=session.id,
                                path_id=path.id,
                                kp_id=key,
                                evidence_type=EvidenceType.INTERVENTION_LOG,
                                payload={"event": "pre_mastered_declared"},
                            ),
                        )
        return _Path(path, session, states, profile).public(course.to_public())

    async def list_courses(self) -> list[CourseSummary]:
        async with self.db.connection() as conn:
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

    async def get_course_chunks(
        self, course_id: str, chunk_ids: list[str]
    ) -> CourseChunksResponse:
        async with self.db.connection() as conn:
            row = await fetch_one(
                conn, "SELECT chunks_json FROM courses WHERE id=?", course_id
            )
        if row is None:
            raise MissingPath("课程不存在")
        by_id = {chunk["chunk_id"]: chunk for chunk in json.loads(row["chunks_json"])}
        result = CourseChunksResponse(course_id=course_id)
        for key in dict.fromkeys(chunk_ids):
            chunk = by_id.get(key)
            if chunk is None:
                result.missing_ids.append(key)
            else:
                result.chunks.append(
                    CourseChunkPublic(
                        chunk_id=key,
                        page_or_section=chunk["page_or_section"],
                        heading=chunk["heading"],
                        text=chunk["text"][:2000],
                    )
                )
        return result

    async def get_path(self, path_id: str) -> PathSnapshot:
        async with self.db.read() as conn:
            data = await load_path(conn, path_id)
            row = await fetch_one(
                conn,
                """SELECT id,title,learning_goal,source_filename,source_format,
                    json_array_length(chunks_json) AS chunk_count,status,error_message,created_at,updated_at
                    FROM courses WHERE id=?""",
                data.path.course_id,
            )
            quiz = await _active_quiz(conn, data.session.id)
        snapshot = data.public(CoursePublic(**dict(row)))
        return PathSnapshot(**snapshot.model_dump(), active_quiz=quiz)

    async def get_review_queue(
        self, path_id: str, now: datetime | None = None
    ) -> ReviewQueueResponse:
        async with self.db.read() as conn:
            data = await load_path(conn, path_id)
        return data.queue(now or datetime.now(UTC))

    async def update_review_settings(
        self,
        path_id: str,
        desired_retention: float | None = None,
        strategy_id: ReviewStrategyId | None = None,
        now: datetime | None = None,
    ) -> ReviewQueueResponse:
        if desired_retention is None:
            if strategy_id is None:
                raise ValueError("请指定复习策略或目标保持率")
            desired_retention = get_review_strategy(strategy_id).desired_retention
        validate_desired_retention(desired_retention)
        async with self.db.write() as conn:
            data = await load_path(conn, path_id)
            if strategy_id is not None:
                data.profile.review_strategy_id = ReviewStrategyId(strategy_id)
                await conn.execute(
                    "UPDATE sessions SET learner_profile_json=? WHERE id=?",
                    (data.profile.model_dump_json(), data.session.id),
                )
            now = now or datetime.now(UTC)
            changes = []
            for module in data.path.modules:
                for kp in module.knowledge_points:
                    state = data.states[kp.id]
                    if state.retention.keys() == {"desired_retention"}:
                        state.retention = {"desired_retention": desired_retention}
                        changes.append((json.dumps(state.retention), path_id, kp.id))
                        continue
                    if not state.retention:
                        continue
                    updated = rescale_desired_retention(
                        RetentionState.model_validate(state.retention),
                        kp.type,
                        desired_retention,
                        now,
                        strategy_id=data.profile.review_strategy_id,
                    )
                    state.retention = updated.model_dump()
                    changes.append((updated.model_dump_json(), path_id, kp.id))
            # Before the first assessment, retain only the preference in one row.
            # No stability or dates are invented.
            if not changes:
                first = data.path.modules[0].knowledge_points[0].id
                data.states[first].retention = {"desired_retention": desired_retention}
                changes.append(
                    (json.dumps(data.states[first].retention), path_id, first)
                )
            await conn.executemany(
                "UPDATE kp_states SET retention_json=? WHERE path_id=? AND kp_id=?",
                changes,
            )
        return data.queue(now)

    async def select_kp(
        self, path_id: str, kp_id: str, action: str
    ) -> SelectKpResponse:
        async with self.db.write() as conn:
            data = await load_path(conn, path_id)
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
                    and not any(
                        kp_id in (frame.origin_kp_id, frame.prereq_kp_id)
                        for frame in data.session.remediation_stack
                    )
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
