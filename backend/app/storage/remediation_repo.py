"""Shared stack transitions. Automatic transitions reuse the turn's transaction."""

import json
from datetime import UTC, datetime
from typing import Literal

from app.domain.models import (
    EvidenceType,
    LearningStage,
    RemediationFrame,
    RemediationReason,
    SelectKpResponse,
)
from app.domain.remediation import (
    RemediationConflict,
    is_remediation_ready_to_return,
    pop_remediation_frame,
    push_remediation_frame,
)
from app.storage.course_repo import MissingPath, TurnConflict, load_path
from app.storage.database import Database, fetch_one
from app.storage.memory_repo import Evidence, insert_evidence


async def ready_to_return(conn, data, frame: RemediationFrame) -> bool:
    key = frame.prereq_kp_id
    kp = next(k for m in data.path.modules for k in m.knowledge_points if k.id == key)
    passed = False
    if frame.initial_stage == LearningStage.MASTERED:
        # Independent Feynman passes are qualitative, not scoring evidence.
        passed = (
            await fetch_one(
                conn,
                """SELECT 1 FROM learning_evidence
            WHERE path_id=? AND kp_id=? AND session_id=? AND thread_id='main'
              AND created_at>? AND evidence_type='evaluation_record'
              AND voided=0 AND is_independent=1 AND assessment_id IS NOT NULL
              AND json_extract(payload_json,'$.verdict')='correct' LIMIT 1""",
                data.path.id,
                key,
                data.session.id,
                frame.pushed_at,
            )
            is not None
        )
    return is_remediation_ready_to_return(frame, kp, data.states[key], passed)


async def _persist(conn, data, stack, frame, *, event, active, turn_id, action=None):
    mode = "remediation" if stack else "study"
    await conn.execute(
        """UPDATE sessions SET active_kp_id=?,mode=?,remediation_stack_json=?,
        updated_at=? WHERE id=?""",
        (
            active,
            mode,
            json.dumps([f.model_dump() for f in stack], ensure_ascii=False),
            datetime.now(UTC).isoformat(),
            data.session.id,
        ),
    )
    payload = {"event": event, **frame.model_dump(), "depth": len(stack)}
    if action:
        payload["action"] = action
    await insert_evidence(
        conn,
        Evidence(
            path_id=data.path.id,
            session_id=data.session.id,
            turn_id=turn_id,
            kp_id=frame.origin_kp_id,
            evidence_type=EvidenceType.INTERVENTION_LOG,
            payload=payload,
        ),
    )


async def push_frame(conn, data, origin, target, reason, detail="", *, turn_id=None):
    stack = push_remediation_frame(
        data.session.remediation_stack,
        origin,
        target,
        data.path.modules,
        data.states,
        reason,
        detail,
        datetime.now(UTC).isoformat(),
    )
    await _persist(
        conn,
        data,
        stack,
        stack[-1],
        event="remediation_pushed",
        active=target,
        turn_id=turn_id,
    )


async def pop_frame(conn, data, action="return", *, turn_id=None):
    frame, stack = pop_remediation_frame(data.session.remediation_stack)
    if action == "return" or await ready_to_return(conn, data, frame):
        await conn.execute(
            """UPDATE kp_states SET consecutive_failures=0,rescue_explain_used=0,
            state_version=state_version+1,updated_at=? WHERE path_id=? AND kp_id=?""",
            (datetime.now(UTC).isoformat(), data.path.id, frame.origin_kp_id),
        )
    await _persist(
        conn,
        data,
        stack,
        frame,
        event="remediation_popped",
        active=frame.origin_kp_id,
        turn_id=turn_id,
        action=action,
    )


async def _unlocked_path(conn, session_id):
    row = await fetch_one(
        conn, "SELECT path_id,interaction_state FROM sessions WHERE id=?", session_id
    )
    if row is None:
        raise MissingPath("学习会话不存在")
    if row["interaction_state"] not in ("idle", "completed") or await fetch_one(
        conn,
        """SELECT 1 FROM quiz_interactions WHERE session_id=? AND thread_id='main'
        AND status IN ('awaiting_input','grading') LIMIT 1""",
        session_id,
    ):
        raise TurnConflict("请等待当前轮次完成或先处理待评价交互")
    return await load_path(conn, row["path_id"], session_id)


class RemediationRepository:
    def __init__(self, db: Database):
        self.db = db

    async def push_remediation(
        self,
        session_id: str,
        prereq_kp_id: str,
        reason: RemediationReason,
        trigger_detail: str = "",
    ) -> SelectKpResponse:
        async with self.db.write() as conn:
            data = await _unlocked_path(conn, session_id)
            origin = data.session.active_kp_id
            if not origin:
                raise TurnConflict("请先选择原知识点")
            try:
                await push_frame(
                    conn, data, origin, prereq_kp_id, reason, trigger_detail
                )
            except RemediationConflict as exc:
                raise TurnConflict(str(exc)) from exc
            return (await load_path(conn, data.path.id, session_id)).selection()

    async def pop_remediation(
        self,
        session_id: str,
        action: Literal["return", "cancel"] = "return",
    ) -> SelectKpResponse:
        async with self.db.write() as conn:
            data = await _unlocked_path(conn, session_id)
            try:
                await pop_frame(conn, data, action)
            except RemediationConflict as exc:
                raise TurnConflict(str(exc)) from exc
            return (await load_path(conn, data.path.id, session_id)).selection()
