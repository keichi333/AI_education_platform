import asyncio
import json
from types import SimpleNamespace

import pytest

from app.domain.models import (
    Course,
    LearnerProfile,
    LearningModule,
    TextChunk,
)
from app.domain.models import TeachingAction as A
from app.engine.llm_client import OpenAICompatLLMClient
from app.engine.orchestrator import TeachingOrchestrator
from app.memory.service import MemoryService
from app.storage.course_repo import CourseRepository
from app.storage.database import connect_database, fetch_one
from app.storage.memory_repo import MemoryRepository
from app.storage.migrations import run_migrations
from app.storage.quiz_repo import QuizRepository
from app.storage.turn_repo import TurnConflict


class FakeLLMClient(OpenAICompatLLMClient):
    def __init__(self, db):
        self.db = db
        self.model = "fake"
        self.outputs = []
        self.calls = []
        self.streams = []
        self.chunks = ["第一段", "第二段"]
        self._sdk = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=self.respond))
        )

    async def check_lock(self):
        async with asyncio.timeout(2), self.db.write():
            pass

    async def respond(self, **kwargs):
        await self.check_lock()
        assert kwargs["extra_body"]["thinking"]["type"] == "disabled"
        self.calls.append(kwargs)
        data = self.outputs.pop(0)
        return SimpleNamespace(
            model=self.model,
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(
                        content=json.dumps(data, ensure_ascii=False)
                    ),
                )
            ],
        )

    async def stream_text(self, messages, options):
        await self.check_lock()
        self.streams.append(json.loads(messages[-1]["content"]))
        for delta in self.chunks:
            if isinstance(delta, Exception):
                raise delta
            if isinstance(delta, asyncio.Event):
                delta.set()
                await asyncio.Future()
            yield delta


@pytest.fixture
async def env():
    async with connect_database(":memory:") as conn:
        await run_migrations(conn)
        courses = CourseRepository(":memory:", conn)
        db = courses.db
        fake = FakeLLMClient(db)
        course = Course(
            id="c",
            title="test",
            learning_goal="goal",
            source_filename="a.md",
            source_format="markdown",
            raw_text="private",
            created_at="t",
            updated_at="t",
            status="ready",
            chunks=[
                TextChunk(
                    chunk_id=k, page_or_section="1", heading="h", text="source-" + k
                )
                for k in "xy"
            ],
        )
        module = LearningModule(
            id="m",
            name="module",
            order=1,
            objective="goal",
            knowledge_points=[
                {
                    "id": k,
                    "name": k,
                    "type": "concept",
                    "summary": "summary",
                    "mastery_criteria": "criteria",
                    "source_chunk_ids": [k],
                    "prerequisite_ids": ["x"] if k == "y" else [],
                }
                for k in "xy"
            ],
        )
        data = await courses.save_course(course, [module])
        service = TeachingOrchestrator(
            db, MemoryService(MemoryRepository(db)), QuizRepository(db), fake
        )

        def run(hint=None, key="r", intent="start", content=None):
            return service.run_teaching_turn(
                data.session.id, key, intent, content, action_hint=hint
            )

        async def collect(*args, **kwargs):
            return [e async for e in run(*args, **kwargs)]

        async def row(sql):
            return await fetch_one(conn, sql)

        yield SimpleNamespace(
            fake=fake, run=run, collect=collect, row=row, sql=conn.execute
        )


def decision(events):
    assert events[-1].event == "done", events[-1]
    assert events[1].data["decision"] == events[-1].data["decision"]
    return events[1].data["decision"]


def choice(**changes):
    return {
        "question_type": "single_choice",
        "prompt_md": "哪一项符合条件？",
        "options": [{"key": "A", "text": "正向"}, {"key": "B", "text": "反向"}],
        "expected_answer": "A",
        "distractor_misconceptions": {
            "B": {
                "misconception_tag": "方向颠倒",
                "diagnosis": "请核对推理的起点和终点。",
            }
        },
        "rubric": "内部量规",
        "explanation": "私有解析",
    } | changes


async def test_stream_checkpoints_replay_and_exclusion(env):
    gen = env.run(A.EXPLAIN_CONCEPT)
    start = await anext(gen)
    assert start.event == "turn_started"
    for key in ("r", "other"):
        with pytest.raises(TurnConflict):
            await env.collect(key=key)
    plan = await anext(gen)
    assert plan.data["decision"]["decision_source"] == "user_intent_fastpath"
    assert (await anext(gen)).data["delta"] == "第一段"
    row = await env.row("SELECT * FROM messages")
    assert row["status"] == "streaming" and row["content_md"] == "第一段"
    tail = [e async for e in gen]
    assert [e.event for e in tail] == ["token", "state_update", "done"]
    assert tail[1].data["kp_states"][0]["learning_stage"] == "covered"
    assert tail[1].data["kp_states"][0]["mastery_score"] == 0
    saved = await env.row("SELECT * FROM teaching_turns")
    assert saved["llm_call_count"] == 1 and saved["first_token_ms"] is not None
    assert saved["decision_source"] == "user_intent_fastpath"
    replay = await env.collect()
    assert replay[0] == start and replay[2].data["delta"] == "第一段第二段"
    assert len(env.fake.streams) == 1 and not env.fake.calls
    decision(await env.collect(A.SOCRATIC_QUESTION, "second", "continue"))
    assert not await env.row("SELECT 1 FROM messages WHERE role='user'")


@pytest.mark.parametrize(
    "level,target,scaffold",
    [
        ("beginner", "easy", "high"),
        ("intermediate", "medium", "medium"),
        ("advanced", "hard", "low"),
    ],
)
async def test_profile_and_planner(env, level, target, scaffold):
    profile = LearnerProfile(learner_level=level, prior_knowledge="基础")
    await env.sql(
        "UPDATE sessions SET learner_profile_json=?", (profile.model_dump_json(),)
    )
    env.fake.outputs = [
        {
            "action": A.EXPLAIN_CONCEPT,
            "rationale": "讲解",
            "scaffolding_level": "medium",
            "target_difficulty": "medium",
        }
    ]
    d = decision(await env.collect(A.ADVANCE_NEXT))
    assert (
        d["kp_id"] == "x"
        and d["target_difficulty"] == target
        and d["scaffolding_level"] == scaffold
    )
    assert d["decision_source"] == "llm_planner"
    assert env.fake.streams[0]["prior_knowledge"] == "基础"
    assert env.fake.streams[0]["teaching_strategy"] == profile.teaching_strategy
    assert "source-x" not in str(env.fake.calls)
    assert env.fake.calls[0]["max_tokens"] == 384


@pytest.mark.parametrize(
    "invalid",
    [
        [{}, {}],
        [{"action": A.ADVANCE_NEXT, "rationale": "跳过", "scaffolding_level": "low"}],
    ],
)
async def test_invalid_plan_falls_back(env, invalid):
    env.fake.outputs = list(invalid)
    d = decision(await env.collect(A.POP_QUIZ))
    assert d["action"] == A.EXPLAIN_CONCEPT and d["decision_source"] == "fallback"
    assert len(env.fake.calls) == len(invalid)


async def test_singleton_and_probe_evaluation(env):
    await env.sql("UPDATE kp_states SET consecutive_explains=2 WHERE kp_id='x'")
    events = await env.collect(A.EXPLAIN_CONCEPT)
    assert decision(events)["decision_source"] == "guardrail_fastpath"
    assert (
        not env.fake.calls
        and events[-2].data["session_interaction_state"] == "awaiting_probe"
    )
    env.fake.outputs = [
        {
            "user_intent": "answer",
            "verdict": "correct",
            "feedback_md": "理解正确",
            "error_type": None,
            "misconception_tag": None,
        }
    ]
    reply = await env.collect(A.EXPLAIN_CONCEPT, "reply", "message", "我的回答")
    assert decision(reply)["action"] == A.EXPLAIN_CONCEPT
    assert reply[-2].data["session_interaction_state"] == "idle"
    assert (await env.row("SELECT status FROM quiz_interactions"))[0] == "graded"
    assert (
        await env.row(
            "SELECT llm_call_count FROM teaching_turns WHERE request_id='reply'"
        )
    )[0] == 2


async def test_retell_clarification(env):
    await env.collect(A.EXPLAIN_CONCEPT)
    events = await env.collect(A.FEYNMAN_RETELL, "retell", "continue")
    assert events[-2].data["session_interaction_state"] == "awaiting_retell"
    env.fake.outputs = [
        {
            "user_intent": "ask_clarification",
            "verdict": "ungraded",
            "feedback_md": "",
            "error_type": None,
            "misconception_tag": None,
        }
    ]
    reply = await env.collect(A.ADVANCE_NEXT, "reply", "message", "什么意思？")
    assert reply[-2].data["session_interaction_state"] == "awaiting_retell"
    assert reply[-2].data["kp_states"] == events[-2].data["kp_states"]
    assert (
        await env.row(
            "SELECT count(*) FROM learning_evidence WHERE evidence_type='dialogue_signal'"
        )
    )[0] == 1


async def test_quiz_correction_public_card_and_clarification(env):
    await env.collect(A.EXPLAIN_CONCEPT)
    env.fake.outputs = [choice(prompt_md="答案是A"), choice()]
    events = await env.collect(A.POP_QUIZ, "quiz", "continue")
    assert [e.event for e in events] == [
        "turn_started",
        "planning",
        "quiz_card",
        "state_update",
        "done",
    ]
    assert events[2].data["quiz"]["assessment_kind"] == "application"
    assert len(env.fake.streams) == 1 and len(env.fake.calls) == 2
    assert "expected_answer" not in str(events) and "私有解析" not in str(events)
    saved = await env.row("SELECT * FROM teaching_turns WHERE request_id='quiz'")
    assert saved["llm_call_count"] == 2 and saved["retry_count"] == 1
    assert (
        "内部量规"
        not in (
            await env.row("SELECT blocks_json FROM messages WHERE blocks_json!='[]'")
        )[0]
    )
    assert (await env.collect(key="quiz"))[2] == events[2]
    env.fake.chunks = ["选", "A"]
    reply = await env.collect(A.ADVANCE_NEXT, "reply", "message", "题意？")
    assert "选A" not in str(reply)
    assert reply[-2].data["session_interaction_state"] == "awaiting_quiz"
    assert reply[-2].data["kp_states"] == events[-2].data["kp_states"]
    assert "expected_answer" not in str(env.fake.streams)


@pytest.mark.parametrize(
    "bad",
    [
        choice(options=[]),
        choice(expected_answer="C"),
        choice(prompt_md="选A"),
        choice(prompt_md="  "),
        choice(prompt_md="答案是正向"),
    ],
)
async def test_quiz_fallback(env, bad):
    await env.collect(A.EXPLAIN_CONCEPT)
    env.fake.outputs = [bad, bad]
    events = await env.collect(A.POP_QUIZ, "quiz", "continue")
    assert decision(events)["action"] == A.SOCRATIC_QUESTION
    assert decision(events)["decision_source"] == "fallback"
    assert len(env.fake.calls) == 2 and not await env.row(
        "SELECT * FROM quiz_interactions"
    )
    assert all(e.event != "quiz_card" for e in events)


@pytest.mark.parametrize("interrupt", ["close", "error", "cancel"])
async def test_interruption(env, interrupt):
    pause = asyncio.Event()
    env.fake.chunks = [
        "部分",
        pause if interrupt == "cancel" else RuntimeError("private"),
    ]
    gen = env.run(A.EXPLAIN_CONCEPT)
    for name in ("turn_started", "planning", "token"):
        assert (await anext(gen)).event == name
    if interrupt == "close":
        await gen.aclose()
    elif interrupt == "cancel":
        task = asyncio.create_task(anext(gen))
        await asyncio.wait_for(pause.wait(), 2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    else:
        error = await anext(gen)
        assert error.event == "error" and "private" not in str(error)
    status = "failed" if interrupt == "error" else "aborted"
    assert (await env.row("SELECT interaction_state FROM sessions"))[0] == "idle"
    assert (await env.row("SELECT status FROM teaching_turns"))[0] == status
    assert tuple(await env.row("SELECT status,content_md FROM messages")) == (
        status,
        "部分",
    )
    assert not await env.row("SELECT * FROM learning_evidence")
    assert (await env.row("SELECT learning_stage FROM kp_states WHERE kp_id='x'"))[
        0
    ] == "not_started"


@pytest.mark.parametrize("completed", [True, False])
async def test_terminals(env, completed):
    if completed:
        await env.sql("UPDATE kp_states SET qualitative_verified=1,mastery_score=1")
    else:
        await env.sql("UPDATE kp_states SET deferred=1")
        await env.sql("UPDATE sessions SET active_kp_id=NULL")
        await env.sql("UPDATE mastery_paths SET current_kp_id=NULL")
    events = await env.collect(A.POP_QUIZ)
    state = events[-2].data
    assert (
        state["course_completed"] == completed
        and state["all_remaining_deferred"] != completed
    )
    assert state["session_interaction_state"] == ("completed" if completed else "idle")
    assert not env.fake.calls and not env.fake.streams
    assert not await env.row(
        "SELECT * FROM learning_evidence WHERE evidence_type='learning_exposure'"
    )


async def test_advance_and_remediate(env):
    await env.sql(
        "UPDATE kp_states SET qualitative_verified=1,mastery_score=1 WHERE kp_id='x'"
    )
    events = await env.collect(A.ADVANCE_NEXT)
    assert events[-2].data["active_kp_id"] == events[-2].data["current_kp_id"] == "y"
    await env.sql(
        "UPDATE kp_states SET qualitative_verified=0,mastery_score=0,consecutive_failures=2"
    )
    await env.sql(
        "UPDATE sessions SET learner_profile_json=?",
        (LearnerProfile(learner_level="advanced").model_dump_json(),),
    )
    d = decision(await env.collect(A.REMEDIATE_PREREQ, "next", "continue"))
    assert d["target_difficulty"] == "easy" and d["scaffolding_level"] == "high"
    assert "source-x" in str(env.fake.streams[-1]["prerequisite"])


async def test_cancel_after_grading_claim_commit(env, monkeypatch):
    await env.collect(A.DIAGNOSE_PROBE)
    claim = QuizRepository.claim_for_grading

    async def cancel_after_commit(*args, **kwargs):
        await claim(*args, **kwargs)
        raise asyncio.CancelledError

    monkeypatch.setattr(QuizRepository, "claim_for_grading", cancel_after_commit)
    with pytest.raises(asyncio.CancelledError):
        await env.collect(None, "reply", "message", "作答")
    assert (await env.row("SELECT interaction_state FROM sessions"))[
        0
    ] == "awaiting_probe"
    assert tuple(
        await env.row("SELECT status,submit_request_id FROM quiz_interactions")
    ) == ("awaiting_input", None)
    assert (
        await env.row("SELECT status FROM teaching_turns WHERE request_id='reply'")
    )[0] == "aborted"


async def test_atomic_card_rollback(env):
    await env.collect(A.EXPLAIN_CONCEPT)
    await env.sql("""CREATE TRIGGER reject_action BEFORE INSERT ON learning_evidence
        BEGIN SELECT RAISE(ABORT,'failed evidence'); END""")
    env.fake.outputs = [choice()]
    events = await env.collect(A.POP_QUIZ, "quiz", "continue")
    assert events[-1].event == "error" and events[-1].data["phase"] == "persist"
    assert all(e.event != "quiz_card" for e in events)
    assert not await env.row("SELECT 1 FROM quiz_interactions")
    assert (await env.row("SELECT interaction_state FROM sessions"))[0] == "idle"
    assert (await env.row("SELECT status FROM teaching_turns WHERE request_id='quiz'"))[
        0
    ] == "failed"


async def test_review_does_not_reopen_course(env):
    await env.sql("UPDATE kp_states SET qualitative_verified=1,mastery_score=1")
    done = await env.collect()
    events = await env.collect(A.POP_QUIZ, "review", "message", "请再解释一下")
    assert decision(events)["action"] == A.EXPLAIN_CONCEPT
    assert events[-2].data["session_interaction_state"] == "completed"
    assert events[-2].data["kp_states"] == done[-2].data["kp_states"]
    assert not env.fake.calls and len(env.fake.streams) == 1


async def test_failed_quiz_never_bypasses_rescue_guard(env):
    await env.sql(
        "UPDATE kp_states SET consecutive_failures=2,rescue_explain_used=1,qualitative_verified=1"
    )
    env.fake.outputs = [{}, {}]
    events = await env.collect(A.POP_QUIZ)
    assert [e.event for e in events] == ["turn_started", "error"]
    assert events[-1].data["retryable"]
    assert not env.fake.streams
    assert (await env.row("SELECT interaction_state FROM sessions"))[0] == "idle"
