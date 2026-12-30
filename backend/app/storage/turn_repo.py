"""Short, atomic persistence boundaries for a single teaching turn."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import perf_counter
from uuid import uuid4

from pydantic import Field

from app.domain.learner_model import build_micro_plan
from app.domain.mastery import apply_exposure_update, apply_probe_update
from app.domain.models import (
    ChatMessagePublic,
    ContentBlockEnvelope,
    EvidenceType,
    GradeResult,
    KPStatePublic,
    LearnerProfile,
    Model,
    PublicDecisionSummary,
    QuizCardPublic,
    QuizContract,
    RemediationReason,
    SessionPublic,
    StudentTurnIntent,
)
from app.domain.models import TeachingAction as A
from app.engine.prompts import PROMPT_VERSION
from app.storage import remediation_repo
from app.storage.branch_repo import BranchConflict, read_branch
from app.storage.course_repo import TurnConflict, load_path
from app.storage.database import Database, fetch_one
from app.storage.memory_repo import Evidence, insert_evidence
from app.storage.quiz_repo import (
    insert_quiz,
    read_quiz,
    set_session_state,
    waiting_state,
)


class SessionNotFound(LookupError):
    pass


class SessionMessagesSnapshot(Model):
    session: SessionPublic
    messages: list[ChatMessagePublic]
    active_quiz: QuizCardPublic | None
    kp_states: list[KPStatePublic]
    path_progress_pct: float = Field(ge=0, le=100)
    course_completed: bool
    all_remaining_deferred: bool


_CITABLE_ACTIONS = (A.EXPLAIN_CONCEPT, A.REMEDIATE_PREREQ)


def _source_map(path):
    return {
        kp.id: kp.source_chunk_ids
        for module in path.modules
        for kp in module.knowledge_points
    }


def _message_source_chunk_ids(
    role: str,
    thread_id: str,
    kp_id: str | None,
    decision: PublicDecisionSummary | None,
    kp_chunk_map: dict[str, list[str]],
    *,
    mode: str | None = None,
) -> list[str]:
    if role != "assistant" or not kp_id or kp_id not in kp_chunk_map:
        return []
    if thread_id == "main" and (
        mode in ("redirect", "clarify")
        or decision is None
        or decision.action not in _CITABLE_ACTIONS
    ):
        return []
    return list(dict.fromkeys(kp_chunk_map[kp_id]))


async def _non_teaching_modes(conn, session_id, turn_id=None):
    # Clarification and redirection share the explanation action but give no source access.
    rows = await conn.execute_fetchall(
        """SELECT turn_id, CASE WHEN json_valid(payload_json)
           THEN json_extract(payload_json,'$.mode') END AS turn_mode
           FROM learning_evidence WHERE session_id=? AND evidence_type='intervention_log'
           AND (? IS NULL OR turn_id=?) AND turn_mode IN ('redirect','clarify')""",
        (session_id, turn_id, turn_id),
    )
    return {row["turn_id"]: row["turn_mode"] for row in rows}


async def load_session_messages(
    db: Database, session_id: str, thread_id: str = "main"
) -> SessionMessagesSnapshot:
    if not thread_id.strip():
        raise ValueError("thread_id 不能为空")
    async with db.read() as conn:
        session_row = await fetch_one(
            conn, "SELECT path_id FROM sessions WHERE id=?", session_id
        )
        if session_row is None:
            raise SessionNotFound("会话不存在")
        if thread_id != "main":
            await read_branch(conn, session_id, thread_id)
        data = await load_path(conn, session_row["path_id"], session_id)
        selection = data.selection()
        active_row = await fetch_one(
            conn,
            """SELECT id FROM quiz_interactions WHERE session_id=? AND thread_id=?
            AND status IN ('awaiting_input','grading')""",
            session_id,
            thread_id,
        )
        active_quiz = (
            (await read_quiz(conn, active_row["id"])).quiz.to_public()
            if active_row
            else None
        )
        rows = await conn.execute_fetchall(
            """SELECT id,turn_id,thread_id,seq_no,role,kp_id,status,content_md,
            blocks_json,decision_json,created_at
            FROM messages WHERE session_id=? AND thread_id=?
            ORDER BY seq_no ASC""",
            (session_id, thread_id),
        )
        kp_chunk_map = _source_map(data.path)
        modes = (
            await _non_teaching_modes(conn, session_id) if thread_id == "main" else {}
        )
        messages: list[ChatMessagePublic] = []
        for row in rows:
            blocks: list[ContentBlockEnvelope] = []
            for raw_block in json.loads(row["blocks_json"]):
                envelope = ContentBlockEnvelope.model_validate(raw_block)
                if envelope.type == "quiz_card":
                    quiz_row = await fetch_one(
                        conn,
                        "SELECT id FROM quiz_interactions WHERE id=? AND session_id=?",
                        envelope.block_id,
                        session_id,
                    )
                    if quiz_row is not None:
                        envelope = envelope.model_copy(
                            update={
                                "payload": (await read_quiz(conn, quiz_row["id"]))
                                .quiz.to_public()
                                .model_dump(mode="json")
                            }
                        )
                blocks.append(envelope)
            decision = (
                PublicDecisionSummary.model_validate_json(row["decision_json"])
                if row["decision_json"]
                else None
            )
            messages.append(
                ChatMessagePublic(
                    id=row["id"],
                    turn_id=row["turn_id"],
                    thread_id=row["thread_id"],
                    seq_no=row["seq_no"],
                    role=row["role"],
                    kp_id=row["kp_id"],
                    status=row["status"],
                    content_md=row["content_md"],
                    blocks=blocks,
                    decision=decision,
                    source_chunk_ids=_message_source_chunk_ids(
                        row["role"],
                        thread_id,
                        row["kp_id"],
                        decision,
                        kp_chunk_map,
                        mode=modes.get(row["turn_id"]),
                    )
                    if row["status"] == "completed"
                    else [],
                    created_at=row["created_at"],
                )
            )
        return SessionMessagesSnapshot(
            session=selection.session,
            messages=messages,
            active_quiz=active_quiz,
            kp_states=selection.kp_states,
            path_progress_pct=selection.path_progress_pct,
            course_completed=selection.course_completed,
            all_remaining_deferred=selection.all_remaining_deferred,
        )


def now():
    return datetime.now(UTC).isoformat()


@dataclass
class Turn:
    session_id: str
    request_id: str
    intent: str
    thread_id: str
    id: str = field(default_factory=lambda: str(uuid4()))
    message_id: str = field(default_factory=lambda: str(uuid4()))
    started: float = field(default_factory=perf_counter)
    path_id: str = ""
    kp_id: str = ""
    original_state: str = "idle"
    assistant_seq: int = 0
    source_chunk_ids: list[str] = field(default_factory=list)
    profile: LearnerProfile = field(default_factory=LearnerProfile)
    pending: QuizContract | None = None
    decision: PublicDecisionSummary | None = None
    visual: ContentBlockEnvelope | None = None
    retell_grade: GradeResult | None = None
    text: str = ""
    first_token_ms: int | None = None
    call_count: int = 0
    retries: int = 0
    model: str | None = None
    phase: str = "eval"
    mode: str = "teach"
    student_intent: str | None = None
    override_guidance: str | None = None
    next_id: str | None = None
    remediation_target: str | None = None
    is_retention_review: bool = False
    compact: bool = False

    def elapsed(self):
        return round(1000 * (perf_counter() - self.started))


async def _pending(conn, turn):
    row = await fetch_one(
        conn,
        """SELECT id FROM quiz_interactions WHERE session_id=? AND thread_id=?
        AND status='awaiting_input'""",
        turn.session_id,
        turn.thread_id,
    )
    return (await read_quiz(conn, row["id"])).quiz if row else None


def _state(data, turn, completed_at):
    # The same completed turn must replay the same retention clock.
    at = datetime.fromisoformat(completed_at) if completed_at else None
    result = data.selection(at).model_dump(mode="json", exclude={"session", "path_id"})
    return {
        "turn_id": turn.id,
        "session_interaction_state": data.session.interaction_state,
        "remediation_stack": [
            f.model_dump(mode="json") for f in data.session.remediation_stack
        ],
        **result,
    }


async def _replay(conn, turn, row):
    turn.id, turn.message_id, turn.kp_id = (
        row["id"],
        row["assistant_message_id"],
        row["kp_id"],
    )
    turn.decision = PublicDecisionSummary.model_validate_json(row["decision_json"])
    saved = await fetch_one(
        conn, "SELECT content_md,blocks_json FROM messages WHERE id=?", turn.message_id
    )
    turn.text = saved["content_md"]
    for block in json.loads(saved["blocks_json"]):
        if block["type"] in (
            "step_svg",
            "interactive_widget",
            "feynman_diff",
            "feynman_persona",
        ):
            turn.visual = ContentBlockEnvelope.model_validate(block)
            break
    if turn.thread_id != "main":
        point = await fetch_one(
            conn,
            """SELECT json_extract(k.value,'$.source_chunk_ids') FROM mastery_paths p,
               json_each(p.modules_json) m,json_each(m.value,'$.knowledge_points') k
               WHERE p.id=? AND json_extract(k.value,'$.id')=?""",
            turn.path_id,
            turn.kp_id,
        )
        turn.source_chunk_ids = _message_source_chunk_ids(
            "assistant",
            turn.thread_id,
            turn.kp_id,
            turn.decision,
            {turn.kp_id: json.loads(point[0])} if point else {},
        )
        return None, None
    # Reuse the path required for state_update. Never bind an old message to the current KP.
    data = await load_path(conn, turn.path_id, turn.session_id)
    if turn.decision.action in _CITABLE_ACTIONS:
        modes = await _non_teaching_modes(conn, turn.session_id, turn.id)
        turn.source_chunk_ids = _message_source_chunk_ids(
            "assistant",
            turn.thread_id,
            turn.kp_id,
            turn.decision,
            _source_map(data.path),
            mode=modes.get(turn.id),
        )
    card = await fetch_one(
        conn, "SELECT id FROM quiz_interactions WHERE turn_id=?", turn.id
    )
    quiz = (await read_quiz(conn, card["id"])).quiz if card else None
    return quiz, _state(data, turn, row["completed_at"])


async def begin(db: Database, turn: Turn, content: str | None):
    async with db.write() as conn:
        session = await fetch_one(
            conn, "SELECT * FROM sessions WHERE id=?", turn.session_id
        )
        if not session:
            raise SessionNotFound("会话不存在")
        turn.path_id = session["path_id"]
        branch = (
            await read_branch(conn, turn.session_id, turn.thread_id)
            if turn.thread_id != "main"
            else None
        )
        existing = await fetch_one(
            conn,
            "SELECT * FROM teaching_turns WHERE session_id=? AND request_id=?",
            turn.session_id,
            turn.request_id,
        )
        if existing:
            if existing["thread_id"] != turn.thread_id:
                raise TurnConflict("请求 ID 已用于其他线程")
            if existing["status"] == "completed":
                return await _replay(conn, turn, existing)
            raise TurnConflict("该请求正在执行或已中止，请核对会话状态")
        if await fetch_one(
            conn,
            "SELECT 1 FROM teaching_turns WHERE session_id=? AND thread_id=? AND status='running'",
            turn.session_id,
            turn.thread_id,
        ):
            raise TurnConflict("线程正在生成回答")
        if branch:
            if branch.status != "open":
                raise BranchConflict("分支已结案")
            turn.mode = "branch"
            turn.kp_id = branch.kp_id
        else:
            turn.original_state = session["interaction_state"]
            if turn.original_state in ("generating", "grading"):
                raise TurnConflict("会话正在执行其他操作")
            turn.profile = LearnerProfile.model_validate_json(
                session["learner_profile_json"]
            )
            turn.pending = await _pending(conn, turn)
            if turn.pending and turn.intent != "message":
                raise TurnConflict("请先处理未完成的交互")
            if turn.original_state.startswith("awaiting_") and not turn.pending:
                raise TurnConflict("缺少待评价交互")
            data = await load_path(conn, turn.path_id, turn.session_id)
            turn.kp_id = (
                turn.pending.kp_id
                if turn.pending
                else session["active_kp_id"] or data.path.current_kp_id
            )
            if turn.kp_id is None:
                if not (
                    data.selection().all_remaining_deferred
                    or data.selection().course_completed
                ):
                    raise TurnConflict("请先恢复前置知识点")
                turn.kp_id = next(iter(data.states))
        stamp = now()
        user_id = str(uuid4()) if turn.intent == "message" else None
        await conn.execute(
            """INSERT INTO teaching_turns(id,session_id,thread_id,request_id,intent,kp_id,
            user_message_id,assistant_message_id,prompt_version,created_at) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (
                turn.id,
                turn.session_id,
                turn.thread_id,
                turn.request_id,
                turn.intent,
                turn.kp_id,
                user_id,
                turn.message_id,
                PROMPT_VERSION,
                stamp,
            ),
        )
        seq = (
            await fetch_one(
                conn,
                """SELECT COALESCE(MAX(seq_no),0)+1 AS n FROM messages
            WHERE session_id=? AND thread_id=?""",
                turn.session_id,
                turn.thread_id,
            )
        )["n"]
        sql = """INSERT INTO messages(id,session_id,turn_id,thread_id,parent_thread_id,seq_no,role,kp_id,status,
            content_md,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)"""
        parent = branch.parent_thread_id if branch else None
        if user_id:
            await conn.execute(
                sql,
                (
                    user_id,
                    turn.session_id,
                    turn.id,
                    turn.thread_id,
                    parent,
                    seq,
                    "user",
                    turn.kp_id,
                    "completed",
                    content,
                    stamp,
                    stamp,
                ),
            )
            seq += 1
        turn.assistant_seq = seq
        await conn.execute(
            sql,
            (
                turn.message_id,
                turn.session_id,
                turn.id,
                turn.thread_id,
                parent,
                seq,
                "assistant",
                turn.kp_id,
                "streaming",
                "",
                stamp,
                stamp,
            ),
        )
        if not branch:
            await set_session_state(conn, turn.session_id, "generating")
    return None


async def checkpoint(db: Database, turn: Turn):
    async with db.write() as conn:
        await conn.execute(
            """UPDATE messages SET content_md=?,decision_json=?,updated_at=?
            WHERE id=? AND status='streaming'""",
            (turn.text, turn.decision.model_dump_json(), now(), turn.message_id),
        )


async def _finish(conn, turn, status, blocks="[]") -> str | None:
    stamp = now()
    decision = turn.decision
    summary = decision.model_dump_json() if decision else None
    update = await conn.execute(
        """UPDATE teaching_turns SET status=?,decision_json=?,decision_source=?,
        model_name=?,llm_call_count=?,retry_count=?,first_token_ms=?,total_duration_ms=?,completed_at=?,
        error_code=? WHERE id=? AND status='running'""",
        (
            status,
            summary,
            decision.decision_source if decision else None,
            turn.model,
            turn.call_count,
            turn.retries,
            turn.first_token_ms,
            turn.elapsed(),
            stamp,
            None if status == "completed" else f"{turn.phase}_{status}",
            turn.id,
        ),
    )
    if not update.rowcount:
        return None
    await conn.execute(
        """UPDATE messages SET status=?,content_md=?,blocks_json=?,decision_json=?,updated_at=?
        WHERE id=?""",
        (status, turn.text, blocks, summary, stamp, turn.message_id),
    )
    return stamp


async def interrupt(db: Database, turn: Turn, status: str):
    async with db.write() as conn:
        if not await _finish(conn, turn, status) or turn.thread_id != "main":
            return
        # Cancellation can arrive after the grading claim commits but before
        # the evaluator receives it. Release only this turn's own claim.
        if turn.pending:
            await conn.execute(
                """UPDATE quiz_interactions SET status='awaiting_input',submit_request_id=NULL
                WHERE id=? AND status='grading' AND submit_request_id=?""",
                (turn.pending.quiz_id, turn.id),
            )
        pending = await _pending(conn, turn)
        restore = (
            waiting_state(pending.assessment_kind)
            if pending
            else ("completed" if turn.original_state == "completed" else "idle")
        )
        await set_session_state(conn, turn.session_id, restore)


async def _record_action(conn, turn, data):
    action = turn.decision.action
    fields = {
        "path_id": turn.path_id,
        "session_id": turn.session_id,
        "thread_id": turn.thread_id,
        "kp_id": turn.kp_id,
        "turn_id": turn.id,
    }
    await insert_evidence(
        conn,
        Evidence(
            **fields,
            evidence_type=EvidenceType.INTERVENTION_LOG,
            payload={
                "action": action,
                "mode": turn.mode,
                "student_intent": turn.student_intent,
                "is_retention_review": turn.is_retention_review
                and action in (A.POP_QUIZ, A.FEYNMAN_RETELL),
                "decision_source": turn.decision.decision_source,
            },
        ),
    )
    if turn.student_intent == StudentTurnIntent.CLAIM_UNDERSTOOD:
        await insert_evidence(
            conn,
            Evidence(
                **fields,
                evidence_type=EvidenceType.DIALOGUE_SIGNAL,
                payload={"event": "claim_understood"},
            ),
        )
    if (
        turn.mode == "clarify"
        and waiting_state(turn.pending.assessment_kind) == "awaiting_quiz"
    ):
        await insert_evidence(
            conn,
            Evidence(
                **fields,
                evidence_type=EvidenceType.DIALOGUE_SIGNAL,
                payload={"verdict": "ungraded", "event": "clarification"},
            ),
        )
    if turn.mode != "teach":
        return
    old = data.states[turn.kp_id]
    if action == A.EXPLAIN_CONCEPT:
        state = apply_exposure_update(old)
        await insert_evidence(
            conn,
            Evidence(
                **fields,
                evidence_type=EvidenceType.LEARNING_EXPOSURE,
                payload={"message_id": turn.message_id},
            ),
        )
    elif action == A.DIAGNOSE_PROBE:
        state = apply_probe_update(old)
    else:
        state = old.model_copy(
            update={
                "consecutive_explains": 0,
                "turns_spent": old.turns_spent + 1,
                "state_version": old.state_version + 1,
            }
        )
    updated = await conn.execute(
        """UPDATE kp_states SET learning_stage=?,consecutive_explains=?,
        probe_count=?,rescue_explain_used=?,turns_spent=?,state_version=?,updated_at=?
        WHERE path_id=? AND kp_id=? AND state_version=?""",
        (
            state.learning_stage,
            state.consecutive_explains,
            state.probe_count,
            state.rescue_explain_used,
            state.turns_spent,
            state.state_version,
            now(),
            turn.path_id,
            turn.kp_id,
            old.state_version,
        ),
    )
    if not updated.rowcount:
        raise TurnConflict("知识点状态已变化")


async def complete(db: Database, turn: Turn, quiz: QuizContract | None):
    async with db.write() as conn:
        blocks = [turn.visual.model_dump(mode="json")] if turn.visual else []
        if turn.thread_id != "main":
            if quiz or not await _finish(
                conn, turn, "completed", json.dumps(blocks, ensure_ascii=False)
            ):
                raise TurnConflict("分支轮次无法提交")
            return None
        data = await load_path(conn, turn.path_id, turn.session_id)
        if quiz:
            await insert_quiz(
                conn, quiz, turn.session_id, turn.path_id, turn.thread_id, turn.id
            )
            if turn.decision.action == A.POP_QUIZ:
                block = ContentBlockEnvelope(
                    block_id=quiz.quiz_id,
                    type="quiz_card",
                    payload=quiz.to_public().model_dump(mode="json"),
                )
                blocks.append(block.model_dump(mode="json"))
        completed_at = await _finish(
            conn, turn, "completed", json.dumps(blocks, ensure_ascii=False)
        )
        if not completed_at:
            raise TurnConflict("轮次已结束")
        await _record_action(conn, turn, data)
        stack = data.session.remediation_stack
        if turn.decision.action == A.REMEDIATE_PREREQ and turn.remediation_target:
            await remediation_repo.push_frame(
                conn,
                data,
                turn.kp_id,
                turn.remediation_target,
                RemediationReason.CONSECUTIVE_FAILURES,
                "连续答错，先巩固前置知识。",
                turn_id=turn.id,
            )
        elif turn.decision.action == A.ADVANCE_NEXT:
            returning = bool(stack) and stack[-1].prereq_kp_id == turn.kp_id
            if returning:
                if not await remediation_repo.ready_to_return(conn, data, stack[-1]):
                    raise TurnConflict("前置补学尚未达标")
                await remediation_repo.pop_frame(conn, data, turn_id=turn.id)
            elif not stack:
                await conn.execute(
                    "UPDATE mastery_paths SET current_kp_id=?,updated_at=? WHERE id=?",
                    (turn.next_id, now(), turn.path_id),
                )
            if turn.next_id and not returning:
                await conn.execute(
                    "UPDATE sessions SET active_kp_id=? WHERE id=?",
                    (turn.next_id, turn.session_id),
                )
        # Merge only the suggestion: grading or review settings may have changed the profile.
        plan = turn.profile.micro_plan
        destination = turn.remediation_target or turn.next_id
        if destination and destination != turn.kp_id:
            kp = next(
                k
                for m in data.path.modules
                for k in m.knowledge_points
                if k.id == destination
            )
            plan = build_micro_plan(
                kp,
                data.states[destination],
                data.profile,
                datetime.fromisoformat(completed_at),
            )
        if plan and turn.mode in ("teach", "review"):
            await conn.execute(
                """UPDATE sessions SET learner_profile_json=json_set(
                    learner_profile_json,'$.micro_plan',json(?)) WHERE id=?""",
                (plan.model_dump_json(), turn.session_id),
            )
        pending = quiz or turn.pending
        state = (
            waiting_state(pending.assessment_kind)
            if pending
            else ("completed" if data.selection().course_completed else "idle")
        )
        await set_session_state(conn, turn.session_id, state)
        return _state(
            await load_path(conn, turn.path_id, turn.session_id), turn, completed_at
        )
