"""Transport-independent teaching turns. Close the iterator on disconnect."""

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

from openai import OpenAIError

from app.domain.dag import find_unmastered_prerequisites, topological_order
from app.domain.learner_model import build_micro_plan, learner_model_summary
from app.domain.models import (
    AssessmentKind,
    DecisionSource,
    RemediationReason,
    StudentTurnIntent,
    UserIntent,
    Verdict,
    VisualMode,
)
from app.domain.models import TeachingAction as A
from app.domain.policy import redirect_constraints, review_constraints, select_next_kp
from app.domain.remediation import RemediationConflict, push_remediation_frame
from app.engine import executor, planner, prompts
from app.engine.evaluator import Evaluator, _safe_hint
from app.engine.feynman_diagram import generate_feynman_diff
from app.engine.feynman_persona import generate_feynman_persona
from app.engine.llm_client import LLMClient, StructuredOutputError
from app.engine.visual_generator import generate_visual
from app.memory.service import MemoryService
from app.storage import turn_repo
from app.storage.course_repo import load_path
from app.storage.database import Database
from app.storage.quiz_repo import QuizRepository, waiting_state
from app.storage.remediation_repo import ready_to_return
from app.storage.turn_repo import Turn

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OrchestratorEvent:
    event: str
    data: dict


class _Meter:
    """Per-turn metrics, including the structured client's correction attempt."""

    def __init__(self, client, turn):
        self.client = client
        self.turn = turn

    def _start(self):
        if self.client is None:
            raise RuntimeError("LLM unavailable")
        self.turn.call_count += 1
        self.turn.model = getattr(self.client, "model", None)

    async def complete_json(self, *args, **kwargs):
        self._start()
        try:
            result, metrics = await self.client.complete_json(*args, **kwargs)
        except StructuredOutputError as error:
            self._record(error.metrics)
            raise
        self._record(metrics)
        return result, metrics

    def _record(self, metrics):
        self.turn.model = metrics.model
        self.turn.retries += metrics.retry_count
        self.turn.call_count += metrics.retry_count

    def stream_text(self, messages, options):
        self._start()
        return self.client.stream_text(messages, options)


def _diagnosis_prefix(turn: Turn, messages) -> str:
    """Keep the assessment separate from any new prompt awaiting an answer."""
    grade = turn.retell_grade
    if not grade:
        return ""
    diagnosis = (
        grade.feedback_md.strip()
        or {
            Verdict.CORRECT: "这次复述准确说明了关键关系。",
            Verdict.PARTIAL: "这次复述部分正确，请再核对遗漏的关键关系。",
            Verdict.INCORRECT: "这次复述与教材有出入，请重新核对核心因果关系。",
        }[grade.verdict]
    )
    if not messages:
        # POP_QUIZ and terminal states have no streamed model text.
        turn.text = (diagnosis + "\n\n" + turn.text).strip()
        return ""
    if turn.mode == "teach" and turn.decision.action == A.FEYNMAN_RETELL:
        # The next streamed action supplies the question. Keep the stored review intact.
        diagnosis = re.sub(
            r"([。！？；])\s*请你?(?:先|再|重新)?(?:用自己的话)?"
            r"(?:说明|解释|复述|讲述|讲一遍|想想|想清楚|说说)[^。！？；\n]*[。！？]?$",
            lambda match: "。" if match[1] == "；" else match[1],
            diagnosis,
        )
    return diagnosis + "\n\n"


async def _text(client, messages, turn, prefix=""):
    if turn.text:
        yield turn.text
        return
    if prefix:
        yield prefix
    stream = executor.stream_action(client, messages)
    try:
        if turn.pending:
            # Validate the whole clarification before exposing any partial answer.
            text = "".join([chunk async for chunk in stream])
            try:
                _safe_hint(turn.pending, text)
            except ValueError:
                text = "请指出需要澄清的词语或符号，原问题仍在等待作答。"
            yield text
        else:
            async for delta in stream:
                if delta:
                    yield delta
    finally:
        if hasattr(stream, "aclose"):
            await stream.aclose()


class TeachingOrchestrator:
    def __init__(
        self,
        db: Database,
        memory: MemoryService,
        quiz_repo: QuizRepository,
        llm_client: LLMClient | None,
        planner_client: LLMClient | None = None,
    ):
        self.db = db
        self.memory = memory
        self.quiz_repo = quiz_repo
        self.client = llm_client
        self.planner_client = planner_client or llm_client
        self._compression_tasks: dict[str, asyncio.Task] = {}

    async def close(self):
        tasks = list(self._compression_tasks.values())
        # Never cancel a worker while aiosqlite is opening or closing its connection.
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _compress(self, session_id: str):
        try:
            await self.memory.compress_history(session_id, self.client)
        except Exception as exc:  # noqa: BLE001 - an auxiliary task must not invalidate a completed turn
            logger.warning("Optional summary skipped (%s)", type(exc).__name__)
        finally:
            self._compression_tasks.pop(session_id, None)

    async def _prepare(self, turn, client, content, hint):
        if turn.thread_id != "main":
            turn.phase = "plan"
            context = await self.memory.build_branch_context(
                turn.session_id, turn.path_id, turn.thread_id
            )
            turn.decision = await planner.plan_branch(
                _Meter(self.planner_client, turn),
                turn.id,
                turn.kp_id,
                content if turn.intent == "message" else "",
                turn.compact,
            )
            style = (
                "适配侧栏小卡片，用 2–4 句精炼直答。"
                if turn.compact
                else "针对追问深入解释原因，必要时分步推导。"
            )
            messages = [
                {"role": "system", "content": prompts.BRANCH + style},
                {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
            ]
            turn.phase = "execute"
            return None, messages, None, context
        pending = turn.pending
        if pending and waiting_state(pending.assessment_kind) != "awaiting_quiz":
            evaluator = Evaluator(
                self.quiz_repo,
                client,
                owner_turn_id=turn.id,
                embedder=self.memory.repo.embedder,
            )
            grade = await evaluator.evaluate_conversational_response(pending, content)
            if (
                pending.assessment_kind == AssessmentKind.FEYNMAN
                and grade.user_intent == UserIntent.ANSWER
                and grade.verdict
                in (Verdict.CORRECT, Verdict.PARTIAL, Verdict.INCORRECT)
            ):
                turn.retell_grade = grade
            current = await self.quiz_repo.get_quiz(pending.quiz_id)
            turn.pending = current if current.status == "awaiting_input" else None

        turn.phase = "plan"
        async with self.db.read() as conn:
            data = await load_path(conn, turn.path_id, turn.session_id)
            stack = data.session.remediation_stack
            frame = (
                stack[-1] if stack and stack[-1].prereq_kp_id == turn.kp_id else None
            )
            ready = await ready_to_return(conn, data, frame) if frame else False
        modules = data.path.modules
        points = {kp.id: kp for m in modules for kp in m.knowledge_points}
        kp = points[turn.kp_id]
        # Conversational grading may have changed the profile since this turn began.
        turn.profile = data.profile
        # One planning turn is the lifetime of a suggestion. Recompute from current evidence.
        turn.profile.micro_plan = build_micro_plan(
            kp, data.states[kp.id], turn.profile, datetime.now(UTC)
        )
        waiting = waiting_state(turn.pending.assessment_kind) if turn.pending else None
        rules = planner.constraints_for(
            kp,
            data,
            turn.profile,
            waiting_state=waiting,
            remediation_frame=frame,
            remediation_ready_to_return=ready,
        )
        if rules.all_remaining_deferred:
            turn.mode = "deferred"
            turn.text = "剩余知识点均已暂缓。请在学习路径中选择一个暂缓节点恢复学习。"
        elif (
            rules.course_completed
            and turn.original_state == "completed"
            and turn.intent == "message"
        ):
            turn.mode = "review"
            rules = review_constraints()
        elif rules.course_completed:
            turn.mode = "completed"
            turn.text = f"已掌握全课 {len(points)} 个知识点，包括「{kp.name}」。你可以在学习路径中选择任意节点回顾。"
        elif waiting:
            turn.mode = "clarify"

        context = {}
        if turn.pending or (turn.text and not turn.retell_grade):
            summary = {
                "learner_model": learner_model_summary(
                    turn.profile, data.states[kp.id], data.session.diagnostics
                )
            }
            if turn.pending:
                context = {
                    "question": turn.pending.prompt_md,
                    "student_message": content,
                }
        else:
            ctx = await self.memory.build_turn_context(
                turn.session_id,
                turn.path_id,
                kp.id,
                turn.thread_id,
                micro_plan=turn.profile.micro_plan,
            )
            summary = ctx.planner_summary
            context = ctx.executor_context

        result = await planner.plan(
            _Meter(self.planner_client, turn),
            turn.id,
            turn.profile,
            data.states[kp.id],
            rules,
            summary,
            hint,
            mode=turn.mode,
            user_message=content if turn.intent == "message" else "",
        )
        turn.decision = result.decision
        turn.is_retention_review = rules.is_retention_review
        turn.mode = result.effective_mode
        turn.student_intent = result.student_intent
        turn.override_guidance = result.override_guidance
        if turn.mode == "redirect":
            rules = redirect_constraints()
        if turn.mode == "redirect" or (
            turn.student_intent == StudentTurnIntent.SEEK_ANSWER
            and turn.decision.action == A.SOCRATIC_QUESTION
        ):
            # A bridge or refusal needs no worked examples, criteria or past solutions.
            context = {"knowledge_point": {"name": kp.name}}
            if turn.student_intent == StudentTurnIntent.OFF_TOPIC:
                context["student_message"] = content
        if turn.retell_grade:
            # The comparison is an assessment result, not a planner visual mode.
            turn.decision = turn.decision.model_copy(
                update={"visual_mode": VisualMode.NONE}
            )
        turn.phase = "execute"
        if turn.text:
            return kp, None, None, context
        action = turn.decision.action
        if action == A.REMEDIATE_PREREQ:
            unmet = set(find_unmastered_prerequisites(kp.id, modules, data.states))
            ref = next(key for key in topological_order(modules) if key in unmet)
            prior = await self.memory.build_turn_context(
                turn.session_id, turn.path_id, ref, turn.thread_id
            )
            context["prerequisite"] = {
                key: prior.executor_context[key]
                for key in ("knowledge_point", "source_chunks")
            }
            try:
                push_remediation_frame(
                    stack,
                    kp.id,
                    ref,
                    modules,
                    data.states,
                    RemediationReason.CONSECUTIVE_FAILURES,
                )
            except RemediationConflict:
                pass  # The explanation is still useful at the depth/cycle limit.
            else:
                turn.remediation_target = ref
                context["remediation_target"] = {"id": ref, "name": points[ref].name}
        elif action == A.ADVANCE_NEXT:
            if frame:
                turn.next_id = frame.origin_kp_id
                context["remediation_return"] = "补学完成，回归原知识点"
                turn.decision = turn.decision.model_copy(
                    update={"rationale": "前置补学已达标，回到原知识点继续学习。"}
                )
            elif stack:
                # Reviewing a different node must not pop or advance the main path.
                turn.next_id = stack[-1].prereq_kp_id
            else:
                turn.next_id = select_next_kp(modules, data.states, exclude_kp_id=kp.id)
            if turn.next_id:
                context["next_kp"] = points[turn.next_id].model_dump(mode="json")
            else:
                context["path_status"] = "尚未结课，请先恢复暂缓的前置节点。"

        messages = executor.execution_messages(
            turn.decision,
            turn.profile,
            rules,
            context,
            mode=turn.mode,
            override_guidance=turn.override_guidance,
            diagnosis_shown=turn.retell_grade is not None,
        )
        if action != A.POP_QUIZ:
            return kp, messages, None, context
        try:
            quiz = await executor.generate_quiz(
                client, messages, turn.decision, rules, turn.message_id
            )
        except (StructuredOutputError, OpenAIError, TimeoutError):
            logger.warning("Quiz generation failed for turn %s", turn.id)
            for alternative in (A.SOCRATIC_QUESTION, A.EXPLAIN_CONCEPT):
                if alternative in rules.allowed_actions:
                    turn.decision = turn.decision.model_copy(
                        update={
                            "action": alternative,
                            "decision_source": DecisionSource.FALLBACK,
                            "rationale": "改用另一种方式巩固当前知识点。",
                        }
                    )
                    return (
                        kp,
                        executor.execution_messages(
                            turn.decision,
                            turn.profile,
                            rules,
                            context,
                            mode=turn.mode,
                            override_guidance=turn.override_guidance,
                            diagnosis_shown=turn.retell_grade is not None,
                        ),
                        None,
                        context,
                    )
            raise
        return kp, None, quiz, context

    async def run_teaching_turn(
        self,
        session_id: str,
        request_id: str,
        intent: str,
        content: str | None = None,
        thread_id: str = "main",
        action_hint: A | None = None,
        compact: bool = False,
    ) -> AsyncIterator[OrchestratorEvent]:
        if (
            not request_id.strip()
            or intent not in ("start", "continue", "message")
            or not thread_id.strip()
        ):
            raise ValueError("无效的轮次请求")
        if intent == "message" and not (content and content.strip()):
            raise ValueError("消息不能为空")
        turn = Turn(session_id, request_id, intent, thread_id, compact=compact)
        started = False
        try:
            replay = await turn_repo.begin(self.db, turn, content)
            started = True
            ids = {"turn_id": turn.id, "message_id": turn.message_id}
            yield OrchestratorEvent(
                "turn_started", {**ids, "request_id": request_id, "kp_id": turn.kp_id}
            )
            client = _Meter(self.client, turn)
            if replay:
                quiz, state = replay
            else:
                kp, messages, quiz, context = await self._prepare(
                    turn, client, content, action_hint
                )
                sources = (
                    kp.source_chunk_ids
                    if kp
                    else context["knowledge_point"]["source_chunk_ids"]
                )
                turn.source_chunk_ids = turn_repo._message_source_chunk_ids(
                    "assistant",
                    thread_id,
                    turn.kp_id,
                    turn.decision,
                    {turn.kp_id: sources},
                    mode=turn.mode,
                )
            decision = turn.decision.model_dump(mode="json")
            yield OrchestratorEvent(
                "planning", {"turn_id": turn.id, "decision": decision}
            )
            if replay:
                if turn.text:
                    yield OrchestratorEvent(
                        "token", {**ids, "seq": 1, "delta": turn.text}
                    )
            else:
                if not quiz or turn.retell_grade:
                    seq = flushed = last_ms = 0
                    prefix = _diagnosis_prefix(turn, messages)
                    async with aclosing(
                        _text(client, messages, turn, prefix)
                    ) as chunks:
                        async for delta in chunks:
                            seq += 1
                            if seq == 1:
                                turn.first_token_ms = turn.elapsed()
                            if messages:
                                turn.text += delta
                            if (
                                seq == 1
                                or len(turn.text) - flushed >= 128
                                or turn.elapsed() - last_ms >= 250
                            ):
                                turn.phase = "persist"
                                await turn_repo.checkpoint(self.db, turn)
                                flushed, last_ms = len(turn.text), turn.elapsed()
                                turn.phase = "execute"
                            yield OrchestratorEvent(
                                "token", {**ids, "seq": seq, "delta": delta}
                            )
                    action_text = turn.text[len(prefix) :]
                    if not action_text.strip():
                        raise ValueError("Empty teaching response")
                    if turn.mode == "teach" and not quiz:
                        quiz = executor.conversation_contract(
                            turn.decision.action,
                            kp,
                            action_text,
                            turn.message_id,
                        )
                mode = turn.decision.visual_mode
                block_type = None
                if turn.retell_grade:
                    block_type = "feynman_diff"
                elif turn.mode == "teach" and turn.decision.action == A.FEYNMAN_RETELL:
                    block_type = "feynman_persona"
                elif (
                    turn.mode != "redirect" and quiz is None and mode != VisualMode.NONE
                ):
                    block_type = mode.value
                if block_type:
                    turn.phase = "persist"
                    await turn_repo.checkpoint(self.db, turn)
                    turn.phase = "execute"
                    block_id = str(uuid4())
                    yield OrchestratorEvent(
                        "block_start",
                        {**ids, "block_id": block_id, "block_type": block_type},
                    )
                    try:
                        if turn.retell_grade:
                            turn.visual = await generate_feynman_diff(
                                client,
                                block_id,
                                kp,
                                context["source_chunks"],
                                content,
                                turn.retell_grade,
                            )
                        elif block_type == "feynman_persona":
                            persona = await generate_feynman_persona(
                                client,
                                block_id,
                                kp,
                                context["source_chunks"],
                                context["kp_state"]["active_misconceptions"],
                            )
                            if quiz is not None:
                                peer = persona.payload
                                quiz.prompt_md += f"\n\n【同伴困惑】{peer['persona_name']}：{peer['confused_statement']}"
                            turn.visual = persona
                        else:
                            turn.visual = await generate_visual(
                                client,
                                mode,
                                block_id,
                                context,
                                turn.text,
                                content if intent == "message" else None,
                            )
                    except (
                        ValueError,
                        OpenAIError,
                        OSError,
                        RuntimeError,
                        LookupError,
                        AssertionError,
                    ) as exc:
                        if (
                            isinstance(exc, (LookupError, AssertionError))
                            and block_type != "feynman_persona"
                        ):
                            raise
                        # The optional visual must never discard a completed explanation.
                        logger.warning(
                            "Visual %s omitted for turn %s (%s)",
                            block_type,
                            turn.id,
                            type(exc).__name__,
                        )
                turn.phase = "persist"
                state = await turn_repo.complete(self.db, turn, quiz)
                if (
                    thread_id == "main"
                    and turn.assistant_seq >= 8
                    and session_id not in self._compression_tasks
                ):
                    self._compression_tasks[session_id] = asyncio.create_task(
                        self._compress(session_id)
                    )
            if turn.visual:
                yield OrchestratorEvent(
                    "content_block",
                    {**ids, "block": turn.visual.model_dump(mode="json")},
                )
            if quiz and turn.decision.action == A.POP_QUIZ:
                yield OrchestratorEvent(
                    "quiz_card",
                    {
                        "turn_id": turn.id,
                        "quiz": quiz.to_public().model_dump(mode="json"),
                    },
                )
            if state is not None:
                yield OrchestratorEvent("state_update", state)
            yield OrchestratorEvent(
                "done",
                {
                    **ids,
                    "persisted": True,
                    "decision": decision,
                    "source_chunk_ids": turn.source_chunk_ids,
                },
            )
        except (asyncio.CancelledError, GeneratorExit):
            await asyncio.shield(turn_repo.interrupt(self.db, turn, "aborted"))
            raise
        except Exception as exc:
            if not started:
                raise
            logger.error(
                "Turn %s failed in %s (%s)", turn.id, turn.phase, type(exc).__name__
            )
            await turn_repo.interrupt(self.db, turn, "failed")
            yield OrchestratorEvent(
                "error",
                {
                    "turn_id": turn.id,
                    "phase": turn.phase,
                    "code": f"{turn.phase}_failed",
                    "message": "本轮未完成，请刷新会话后重试。",
                    "retryable": True,
                    "recover_via_messages": True,
                },
            )
