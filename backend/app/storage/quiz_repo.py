"""Quiz ownership transitions. No model calls are made in this module."""

import json
from dataclasses import dataclass
from datetime import UTC, datetime

from aiosqlite import Connection

from app.domain.models import AssessmentKind, EvidenceType, QuizContract, UserIntent
from app.storage.database import Database, fetch_one
from app.storage.memory_repo import Evidence, insert_evidence


class QuizConflict(RuntimeError):
    """Map to HTTP 409 at the API boundary."""


class QuizNotFound(LookupError):
    pass


@dataclass(frozen=True)
class Interaction:
    quiz: QuizContract
    path_id: str
    session_id: str
    thread_id: str
    turn_id: str | None
    request_id: str | None
    user_intent: UserIntent | None

    @property
    def waiting_state(self) -> str:
        return waiting_state(self.quiz.assessment_kind)

    def evidence(
        self,
        kind: EvidenceType,
        payload: dict,
        *,
        independent: bool = False,
        scoring: bool = False,
    ) -> Evidence:
        return Evidence(
            path_id=self.path_id,
            session_id=self.session_id,
            thread_id=self.thread_id,
            turn_id=self.turn_id,
            kp_id=self.quiz.kp_id,
            assessment_id=self.quiz.quiz_id,
            assessment_kind=self.quiz.assessment_kind,
            evidence_type=kind,
            payload=payload,
            is_independent=independent,
            is_scoring_evidence=scoring,
        )


def waiting_state(kind: AssessmentKind) -> str:
    if kind == AssessmentKind.FEYNMAN:
        return "awaiting_retell"
    if kind in (AssessmentKind.DIAGNOSTIC, AssessmentKind.SOCRATIC):
        return "awaiting_probe"
    return "awaiting_quiz"


async def read_quiz(conn: Connection, quiz_id: str) -> Interaction:
    row = await fetch_one(conn, "SELECT * FROM quiz_interactions WHERE id=?", quiz_id)
    if row is None:
        raise QuizNotFound("待评价交互不存在")
    fields = {k: v for k, v in dict(row).items() if k in QuizContract.model_fields}
    quiz = QuizContract(
        **fields,
        quiz_id=quiz_id,
        options=json.loads(row["options_json"]),
        hints_given=json.loads(row["hints_given_json"] or "[]"),
        distractor_misconceptions=json.loads(
            row["distractor_misconceptions_json"] or "{}"
        ),
        accepted_answers=json.loads(row["accepted_answers_json"]),
        rubric_criteria=json.loads(row["rubric_criteria_json"]),
        criteria_results=json.loads(row["criteria_results_json"]),
    )
    return Interaction(
        quiz,
        row["path_id"],
        row["session_id"],
        row["thread_id"],
        row["turn_id"],
        row["submit_request_id"],
        UserIntent(row["user_intent"]) if row["user_intent"] else None,
    )


async def insert_quiz(
    conn: Connection,
    contract: QuizContract,
    session_id: str,
    path_id: str,
    thread_id: str = "main",
    turn_id: str | None = None,
) -> None:
    """For use within an existing turn transaction. The caller sets session state."""
    if contract.status != "awaiting_input":
        raise ValueError("New interactions must be awaiting input")
    if not await fetch_one(
        conn,
        """SELECT 1 FROM sessions s JOIN kp_states k ON k.path_id=s.path_id
            WHERE s.id=? AND s.path_id=? AND k.kp_id=?""",
        session_id,
        path_id,
        contract.kp_id,
    ):
        raise QuizNotFound("会话、路径与知识点不匹配")
    if await fetch_one(
        conn,
        """SELECT 1 FROM quiz_interactions WHERE session_id=? AND thread_id=?
            AND status IN ('awaiting_input','grading')""",
        session_id,
        thread_id,
    ):
        raise QuizConflict("已有未完成的交互")
    await conn.execute(
        """INSERT INTO quiz_interactions(id,session_id,thread_id,path_id,kp_id,turn_id,
        message_id,assessment_kind,question_type,prompt_md,options_json,expected_answer,
        accepted_answers_json,rubric,rubric_criteria_json,criteria_results_json,
        distractor_misconceptions_json,explanation,hint_text,hints_given_json,assistance_used,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            contract.quiz_id,
            session_id,
            thread_id,
            path_id,
            contract.kp_id,
            turn_id,
            contract.message_id,
            contract.assessment_kind,
            contract.question_type,
            contract.prompt_md,
            json.dumps([o.model_dump() for o in contract.options], ensure_ascii=False),
            contract.expected_answer,
            json.dumps(contract.accepted_answers, ensure_ascii=False),
            contract.rubric,
            json.dumps(
                [c.model_dump() for c in contract.rubric_criteria], ensure_ascii=False
            ),
            json.dumps(
                [r.model_dump() for r in contract.criteria_results], ensure_ascii=False
            ),
            json.dumps(
                {
                    k: v.model_dump()
                    for k, v in contract.distractor_misconceptions.items()
                },
                ensure_ascii=False,
            ),
            contract.explanation,
            contract.hint_text,
            json.dumps(contract.hints_given, ensure_ascii=False),
            contract.assistance_used,
            datetime.now(UTC).isoformat(),
        ),
    )


async def set_session_state(conn: Connection, session_id: str, state: str) -> None:
    await conn.execute(
        "UPDATE sessions SET interaction_state=?,updated_at=? WHERE id=?",
        (state, datetime.now(UTC).isoformat(), session_id),
    )


async def record_hint(
    conn: Connection, item: Interaction, hint: str | None
) -> list[str]:
    quiz = item.quiz
    given = list(quiz.hints_given) if quiz.assistance_used else []
    if hint:
        given.append(hint)
    await conn.execute(
        """UPDATE quiz_interactions SET assistance_used=1,hint_text=COALESCE(?,hint_text),
           hints_given_json=? WHERE id=?""",
        (hint, json.dumps(given, ensure_ascii=False), quiz.quiz_id),
    )
    level = len(given) or 1
    if not quiz.assistance_used or (hint and level >= 2):
        event = "hint_used" if level == 1 else "hint_escalated"
        await insert_evidence(
            conn,
            item.evidence(
                EvidenceType.BEHAVIOR_SIGNAL, {"event": event, "hint_level": level}
            ),
        )
    return given


class QuizRepository:
    def __init__(self, db: Database):
        self.db = db

    async def create_quiz(
        self,
        contract: QuizContract,
        session_id: str,
        path_id: str,
        thread_id: str = "main",
        turn_id: str | None = None,
    ) -> None:
        async with self.db.write() as conn:
            await insert_quiz(conn, contract, session_id, path_id, thread_id, turn_id)
            await set_session_state(
                conn, session_id, waiting_state(contract.assessment_kind)
            )

    async def get_quiz(self, quiz_id: str) -> QuizContract:
        async with self.db.connection() as conn:
            return (await read_quiz(conn, quiz_id)).quiz

    async def mark_retell_peeked(self, quiz_id: str) -> None:
        # BEGIN IMMEDIATE serializes this check with claim_for_grading.
        async with self.db.write() as conn:
            item = await read_quiz(conn, quiz_id)
            if (
                item.quiz.status != "awaiting_input"
                or item.quiz.assessment_kind != AssessmentKind.FEYNMAN
            ):
                raise QuizConflict("仅等待作答的费曼复述可以查看原讲解")
            # A hint may already have set assistance_used. Deduplicate the actual event.
            if await fetch_one(
                conn,
                """SELECT 1 FROM learning_evidence
                WHERE assessment_id=? AND evidence_type='behavior_signal'
                AND json_extract(payload_json,'$.event')='retell_peeked'""",
                quiz_id,
            ):
                return
            await conn.execute(
                "UPDATE quiz_interactions SET assistance_used=1 WHERE id=?", (quiz_id,)
            )
            await insert_evidence(
                conn,
                item.evidence(EvidenceType.BEHAVIOR_SIGNAL, {"event": "retell_peeked"}),
            )

    async def claim_for_grading(
        self, quiz_id: str, submit_request_id: str, *, owner_turn_id: str | None = None
    ) -> Interaction:
        if not submit_request_id.strip():
            raise ValueError("Empty submission ID")
        async with self.db.write() as conn:
            item = await read_quiz(conn, quiz_id)
            if item.quiz.status == "graded":
                return item
            updated = await conn.execute(
                """UPDATE quiz_interactions SET status='grading',submit_request_id=?
                WHERE id=? AND status='awaiting_input'""",
                (submit_request_id, quiz_id),
            )
            if updated.rowcount != 1:
                raise QuizConflict("交互已关闭或正在判题")
            if owner_turn_id is not None:
                owner = await fetch_one(
                    conn,
                    """SELECT 1 FROM teaching_turns
                    WHERE id=? AND session_id=? AND thread_id=? AND kp_id=? AND status='running'""",
                    owner_turn_id,
                    item.session_id,
                    item.thread_id,
                    item.quiz.kp_id,
                )
                if not owner or item.waiting_state == "awaiting_quiz":
                    raise QuizConflict("当前轮次无权评价该交互")
                allowed = ("generating", "generating")
            else:
                allowed = ("idle", item.waiting_state)
            session = await conn.execute(
                """UPDATE sessions SET interaction_state='grading',updated_at=?
                WHERE id=? AND interaction_state IN (?,?)""",
                (datetime.now(UTC).isoformat(), item.session_id, *allowed),
            )
            if session.rowcount != 1:
                raise QuizConflict("会话正在执行其他操作")
            return await read_quiz(conn, quiz_id)

    async def release_claim(
        self, item: Interaction, *, resume_turn: bool = False
    ) -> None:
        async with self.db.write() as conn:
            updated = await conn.execute(
                """UPDATE quiz_interactions SET status='awaiting_input',submit_request_id=NULL
                WHERE id=? AND status='grading' AND submit_request_id=?""",
                (item.quiz.quiz_id, item.request_id),
            )
            if updated.rowcount:
                await set_session_state(
                    conn,
                    item.session_id,
                    "generating" if resume_turn else item.waiting_state,
                )

    async def mark_hint_used(self, quiz_id: str, hint_text: str) -> str:
        return (await self.append_hint(quiz_id, hint_text, expected_level=1))[-1]

    async def append_hint(
        self, quiz_id: str, hint_text: str, *, expected_level: int
    ) -> list[str]:
        if not hint_text.strip():
            raise ValueError("Empty hint")
        async with self.db.write() as conn:
            item = await read_quiz(conn, quiz_id)
            quiz = item.quiz
            given = quiz.hints_given if quiz.assistance_used else []
            if 1 <= expected_level <= len(given):
                return given
            if quiz.status != "awaiting_input":
                raise QuizConflict("该题已提交，无法再使用提示")
            if expected_level != len(given) + 1 or expected_level > quiz.max_hints:
                raise QuizConflict("请按顺序逐级获取提示")
            return await record_hint(conn, item, hint_text)
