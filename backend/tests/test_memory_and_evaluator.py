import asyncio
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pytest

from app.domain.models import (
    Course,
    EvidenceType,
    LearningModule,
    QuizContract,
    TextChunk,
)
from app.engine.evaluator import Evaluator, _safe_hint
from app.engine.llm_client import OpenAICompatLLMClient
from app.memory.service import MemoryService
from app.storage.course_repo import CourseRepository
from app.storage.database import connect_database
from app.storage.memory_repo import MemoryRepository
from app.storage.migrations import run_migrations
from app.storage.quiz_repo import QuizConflict, QuizRepository


class FakeLLMClient(OpenAICompatLLMClient):
    def __init__(self, db):
        self.db = db
        self.model = "fake"
        self.calls = []
        self.outputs = []
        self.entered = asyncio.Event()
        self.resume = asyncio.Event()
        self.resume.set()
        self._sdk = SimpleNamespace(
            chat=SimpleNamespace(completions=SimpleNamespace(create=self.respond))
        )

    async def respond(self, **kwargs):
        # A second BEGIN IMMEDIATE must succeed even during grading and hint generation.
        async with asyncio.timeout(2):
            async with self.db.write():
                pass
        self.calls.append(kwargs)
        assert kwargs["extra_body"]["thinking"]["type"] == "disabled"
        self.entered.set()
        await self.resume.wait()
        data = self.outputs.pop(0)
        if isinstance(data, Exception):
            raise data
        content = (
            data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        )
        return SimpleNamespace(
            model=self.model,
            choices=[
                SimpleNamespace(
                    finish_reason="stop", message=SimpleNamespace(content=content)
                )
            ],
        )


def review(intent="answer", verdict="correct", tag=None):
    return {
        "user_intent": intent,
        "verdict": verdict,
        "error_type": None,
        "misconception_tag": tag,
        "feedback_md": "检查因果关系",
    }


@pytest.fixture(params=["file", "memory"])
async def env(request):
    with TemporaryDirectory() as directory:
        path = (
            ":memory:"
            if request.param == "memory"
            else str(Path(directory) / "test.db")
        )
        async with connect_database(path) as conn:
            await run_migrations(conn)
            courses = CourseRepository(path, conn if path == ":memory:" else None)
            course = Course(
                id="c",
                title="title",
                learning_goal="goal",
                source_filename="book.md",
                source_format="markdown",
                raw_text="private book",
                created_at="t",
                updated_at="t",
                status="ready",
                chunks=[
                    TextChunk(
                        chunk_id=k, page_or_section="1", heading="h", text="source-" + k
                    )
                    for k in ["x", "y"]
                ],
            )
            module = LearningModule(
                id="m",
                name="module",
                order=1,
                objective="test",
                knowledge_points=[
                    {
                        "id": "k",
                        "name": "kp",
                        "type": "concept",
                        "summary": "s",
                        "mastery_criteria": "c",
                        "source_chunk_ids": ["x"],
                        "prerequisite_ids": [],
                    }
                ],
            )
            data = await courses.save_course(course, [module])
            db = courses.db
            repo = QuizRepository(db)
            fake = FakeLLMClient(db)
            yield SimpleNamespace(
                conn=conn,
                repo=repo,
                courses=courses,
                fake=fake,
                path=data.mastery_path.id,
                session=data.session.id,
                evaluator=Evaluator(repo, fake),
                memory=MemoryService(MemoryRepository(db)),
            )


async def create(env, key="q", kind="application", question="numeric", hint=None):
    contract = QuizContract(
        quiz_id=key,
        kp_id="k",
        assessment_kind=kind,
        question_type=question,
        prompt_md="question",
        expected_answer="42",
        rubric="private rubric",
        explanation="private explanation",
        hint_text=hint,
    )
    await env.repo.create_quiz(contract, env.session, env.path)
    return contract


async def rows(env, query):
    return [dict(r) for r in await env.conn.execute_fetchall(query)]


async def test_tier_one_and_full_history_replay(env):
    first = None
    for i in range(7):
        await create(env, str(i))
        result = await env.evaluator.evaluate_quiz_submission(str(i), f"r{i}", "42")
        assert result.kp_state.independent_attempts == i + 1
        assert result.kp_state.independent_application_successes == i + 1
        assert result.kp_state.state_version == i + 2
        if i == 0:
            first = result
            assert result.kp_state.mastery_score == 0.55
        if i == 1:
            assert result.kp_state.mastery_score == 0.85
    assert not env.fake.calls
    assert await env.evaluator.evaluate_quiz_submission("0", "retry", "wrong") == first
    history = await env.memory.list_scoring_attempts(env.path, "k")
    assert [r.assessment_id for r in history] == list("0123456")
    assert (
        len(
            await rows(
                env, "SELECT * FROM learning_evidence WHERE is_scoring_evidence=1"
            )
        )
        == 7
    )


async def test_claim_race_and_replay(env):
    await create(env, question="short_answer")
    with pytest.raises(QuizConflict):
        await create(env, "other")
    env.fake.outputs = [review()]
    env.fake.resume.clear()
    task = asyncio.create_task(
        env.evaluator.evaluate_quiz_submission("q", "request", "solution")
    )
    async with asyncio.timeout(5):
        await env.fake.entered.wait()
    try:
        assert (await env.repo.get_quiz("q")).status == "grading"
        assert (
            await env.courses.get_path(env.path)
        ).session.interaction_state == "grading"
        with pytest.raises(QuizConflict):
            await env.evaluator.evaluate_quiz_submission("q", "second", "wrong")
        with pytest.raises(QuizConflict):
            await env.evaluator.provide_quiz_hint("q")
    finally:
        env.fake.resume.set()
    result = await task
    assert result.quiz.verdict == "correct"
    assert result.kp_state.independent_attempts == 1
    assert result == await env.evaluator.evaluate_quiz_submission(
        "q", "request", "solution"
    )
    assert len(env.fake.calls) == 1
    assert len(await env.memory.list_scoring_attempts(env.path, "k")) == 1
    assert (await env.courses.get_path(env.path)).session.interaction_state == "idle"


@pytest.mark.parametrize("cached", [True, False])
async def test_hint_persisted_and_not_independent(env, cached):
    text = "先列出已知条件。"
    contract = await create(env, hint=text if cached else None)
    assert contract.to_public().hint_text is None
    assert (await env.courses.get_path(env.path)).active_quiz.hint_text is None
    env.fake.outputs = [{"hint_text": text}]
    hint = await env.evaluator.provide_quiz_hint("q")
    saved = await env.repo.get_quiz("q")
    assert saved.assistance_used and saved.hint_text == hint.hint_text == text
    assert hint == await env.evaluator.provide_quiz_hint("q")
    assert len(env.fake.calls) == (0 if cached else 1)
    assert (
        len(
            await rows(
                env,
                "SELECT * FROM learning_evidence WHERE evidence_type='behavior_signal'",
            )
        )
        == 1
    )
    result = await env.evaluator.evaluate_quiz_submission("q", "r", "42")
    assert result.quiz.verdict == "correct" and result.quiz.assistance_used
    assert result.kp_state.learning_stage == "practiced_assisted"
    assert result.kp_state.assisted_attempts == 1
    assert result.kp_state.mastery_score == result.kp_state.independent_attempts == 0
    (record,) = await rows(
        env, "SELECT * FROM learning_evidence WHERE evidence_type='evaluation_record'"
    )
    assert record["is_independent"] == record["is_scoring_evidence"] == 0


async def test_hint_cannot_arrive_after_submission(env):
    await create(env)
    env.fake.outputs = [{"hint_text": "先列出条件"}]
    env.fake.resume.clear()
    task = asyncio.create_task(env.evaluator.provide_quiz_hint("q"))
    async with asyncio.timeout(5):
        await env.fake.entered.wait()
    try:
        result = await env.evaluator.evaluate_quiz_submission("q", "r", "42")
    finally:
        env.fake.resume.set()
    with pytest.raises(QuizConflict):
        await task
    assert result.kp_state.independent_attempts == 1 and not result.quiz.assistance_used


@pytest.mark.parametrize("intent", ["ask_clarification", "unrelated", "request_hint"])
async def test_retell_clarification_then_answer(env, intent):
    q = await create(env, kind="feynman", question="feynman_retell")
    env.fake.outputs = [review(intent, "incorrect", "false error"), review()]
    before = (await env.courses.get_path(env.path)).kp_states
    result = await env.evaluator.evaluate_conversational_response(
        q, "我没听懂，能再讲一遍吗"
    )
    assert result.user_intent == intent and result.verdict == "ungraded"
    assert len(env.fake.calls) == 1
    pending = await env.courses.get_path(env.path)
    assert (
        pending.kp_states == before
        and pending.session.interaction_state == "awaiting_retell"
    )
    assert pending.active_quiz.status == "awaiting_input"
    assert not await rows(
        env, "SELECT * FROM learning_evidence WHERE evidence_type='evaluation_record'"
    )
    # Caller has a stale contract. The server must re-read assistance_used.
    result = await env.evaluator.evaluate_conversational_response(q, "因果链是……")
    assert result.verdict == "correct" and len(env.fake.calls) == 2
    after = await env.courses.get_path(env.path)
    assert after.session.interaction_state == "idle" and after.active_quiz is None
    assert after.kp_states[0].qualitative_verified == (intent != "request_hint")
    assert after.kp_states[0].independent_attempts == 0


async def test_probe_and_context_isolation(env):
    q = await create(env, kind="diagnostic", question="diagnostic_probe")
    env.fake.outputs = [review(verdict="incorrect", tag="因果颠倒")]
    await env.evaluator.evaluate_conversational_response(q, "学生回答")
    state = (await env.courses.get_path(env.path)).kp_states[0]
    assert state.consecutive_failures == 1 and state.independent_attempts == 0
    assert state.active_misconceptions[0].tag == "因果颠倒"
    for i in range(12):
        await env.conn.execute(
            """INSERT INTO teaching_turns(id,session_id,request_id,created_at)
            VALUES(?,?,?,'t')""",
            (str(i), env.session, str(i)),
        )
        for j, role in enumerate(["user", "assistant"]):
            seq = i * 2 + j
            await env.conn.execute(
                """INSERT INTO messages(id,session_id,turn_id,seq_no,role,content_md,
                blocks_json,decision_json,created_at,updated_at) VALUES(?,?,?,?,?,?,'["private"]','"private"','t','t')""",
                (str(seq), env.session, str(i), seq, role, f"message-{seq}"),
            )
    context = await env.memory.build_turn_context(env.session, env.path, "k")
    assert "source-x" not in json.dumps(context.planner_summary)
    assert context.planner_summary["active_misconceptions"] == ["因果颠倒"]
    executor = context.executor_context
    assert [m["content_md"] for m in executor["messages"]] == [
        f"message-{i}" for i in range(4, 24)
    ]
    assert [c["text"] for c in executor["source_chunks"]] == ["source-x"]
    assert executor["last_feedback"]["feedback_md"] == "检查因果关系"
    assert "private" not in json.dumps(executor)
    assert "expected_answer" not in json.dumps(executor)
    branch = await env.memory.build_turn_context(env.session, env.path, "k", "side")
    assert (
        branch.executor_context["messages"] == []
        and branch.executor_context["last_feedback"] is None
    )


@pytest.mark.parametrize("dialogue", [True, False])
async def test_failed_json_is_ungraded(env, dialogue):
    env.fake.outputs = ["bad", "{"]
    if dialogue:
        q = await create(env, kind="feynman", question="feynman_retell")
        result = await env.evaluator.evaluate_conversational_response(q, "reply")
        assert result.verdict == "ungraded"
    else:
        await create(env, question="short_answer")
        result = await env.evaluator.evaluate_quiz_submission("q", "r", "reply")
        assert result.quiz.verdict == "ungraded"
        assert (
            await env.evaluator.evaluate_quiz_submission("q", "retry", "another")
            == result
        )
    assert len(env.fake.calls) == 2
    assert all(512 <= c["max_tokens"] <= 768 for c in env.fake.calls)
    state = (await env.courses.get_path(env.path)).kp_states[0]
    assert (
        state.state_version == 1
        and state.consecutive_failures == state.independent_attempts == 0
    )
    assert not await rows(
        env, "SELECT * FROM learning_evidence WHERE evidence_type='evaluation_record'"
    )


async def test_rollback_and_release(env):
    await create(env)
    await env.conn.execute("""CREATE TRIGGER fail_update BEFORE UPDATE ON kp_states
        BEGIN SELECT RAISE(ABORT,'failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        await env.evaluator.evaluate_quiz_submission("q", "r", "42")
    snapshot = await env.courses.get_path(env.path)
    assert snapshot.active_quiz.status == "awaiting_input"
    assert snapshot.session.interaction_state == "awaiting_quiz"
    assert not await rows(env, "SELECT * FROM learning_evidence")
    await env.conn.execute("DROP TRIGGER fail_update")
    assert (
        await env.evaluator.evaluate_quiz_submission("q", "r", "42")
    ).kp_state.independent_attempts == 1


def stem_quiz(answer):
    choice = answer.isalpha()
    return QuizContract(
        quiz_id="stem",
        kp_id="k",
        assessment_kind="application",
        question_type="single_choice" if choice else "numeric",
        prompt_md="请判断",
        expected_answer=answer,
        options=[{"key": "A", "text": "线性变换"}, {"key": "B", "text": "非线性变换"}]
        if choice
        else [],
        rubric="内部评分细则",
        explanation="完整推导过程",
    )


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        ("A", "先看 ReLU 和 activation 的关系。"),
        ("A", "把 y = ax + b 写成函数形式。"),
        ("B", "观察 y = ax + b 中的偏置 b。"),
        ("B", "偏置 b"),
        ("A", "a.b 表示对象属性。"),
        ("A", "选项 B 中的参数 a 有什么作用？"),
        ("2", "从 20 开始，检查第 2 步的符号。"),
        ("0", "第 0 步先检查 0.5 和 10 的单位。"),
        ("2", "答案是20吗？"),
    ],
)
def test_stem_hint_allows_variables_and_step_numbers(answer, text):
    _safe_hint(stem_quiz(answer), text)


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        ("A", "选A"),
        ("A", "选项 A"),
        ("A", "答案是Ａ"),
        ("A", "A"),
        ("A", "（A）"),
        ("A", "A. 正确"),
        ("B", "答案为 **B**"),
        ("B", "B 是正确选项"),
        ("A", "应该用线性变换。"),
        ("B", "这里是非线性变换。"),
        ("2", "答案是2"),
        ("42", "最终得到42。"),
        ("0", "结果为 0。"),
        ("2", "2"),
        ("A", "这里是内部评分细则。"),
        ("2", "完整推导过程"),
    ],
)
def test_hint_rejects_explicit_answer_and_private_material(answer, text):
    with pytest.raises(ValueError, match="提示不得包含"):
        _safe_hint(stem_quiz(answer), text)


@pytest.mark.parametrize(
    ("answer", "text", "keep"),
    [
        ("2", "第2步符号有误", True),
        ("2", "第 2 步符号有误，请重新检查 20 的单位。", True),
        ("0", "检查 0.5 的符号。", True),
        ("B", "检查 y = ax + b 的偏置 b。", True),
        ("2", "第2步有误。内部评分细则", False),
        ("A", "答案是A", False),
    ],
)
async def test_stem_feedback_filter(env, answer, text, keep):
    quiz = stem_quiz(answer)
    await env.repo.create_quiz(quiz, env.session, env.path)
    env.fake.outputs = [review(verdict="partial") | {"feedback_md": text}]
    result = await env.evaluator.evaluate_quiz_submission("stem", "r", "请检查我的推导")
    expected = text if keep else ""
    assert result.quiz.feedback_md == expected
    assert (await env.repo.get_quiz("stem")).feedback_md == expected


async def test_concurrent_hints_share_one_generation_and_reject_answer_echo(env):
    await create(env)
    env.fake.outputs = [{"hint_text": "答案是42"}, {"hint_text": "画出已知条件。"}]
    first, second = await asyncio.gather(
        *(env.evaluator.provide_quiz_hint("q") for _ in range(2))
    )
    assert first == second and first.hint_text == "画出已知条件。"
    assert len(env.fake.calls) == 2  # one generation plus its single correction
    assert "expected_answer" not in json.dumps(env.fake.calls[0]["messages"])
    assert len(await rows(env, "SELECT * FROM learning_evidence")) == 1


async def test_semantic_feedback_cannot_echo_grading_secrets(env):
    await create(env, question="short_answer")
    env.fake.outputs = [
        review(verdict="partial", tag="private rubric") | {"feedback_md": "答案是42"}
    ]
    result = await env.evaluator.evaluate_quiz_submission("q", "r", "answer")
    assert result.quiz.verdict == "partial" and result.kp_state.mastery_score == 0.5
    assert not result.quiz.feedback_md and not result.kp_state.active_misconceptions
    context = await env.memory.build_turn_context(env.session, env.path, "k")
    assert "private" not in json.dumps(context.executor_context)
    assert "42" not in context.executor_context["last_feedback"]["feedback_md"]


async def test_evidence_defaults_filter_and_chronology(env):
    fields = {
        "session_id": env.session,
        "path_id": env.path,
        "kp_id": "k",
        "payload": {"verdict": "correct"},
    }
    for kind in EvidenceType:
        await env.memory.append_evidence(**fields, evidence_type=kind)
    audit = await rows(env, "SELECT * FROM learning_evidence")
    assert len(audit) == 7 and not any(
        r["is_independent"] or r["is_scoring_evidence"] for r in audit
    )
    assert await env.memory.list_scoring_attempts(env.path, "k") == []
    fields.update(
        evidence_type="evaluation_record",
        assessment_kind="recall",
        is_independent=True,
        is_scoring_evidence=True,
    )
    for key in ("old", "void", "new"):
        await env.memory.append_evidence(**fields, assessment_id=key)
    await env.conn.execute(
        "UPDATE learning_evidence SET voided=1 WHERE assessment_id='void'"
    )
    history = await env.memory.list_scoring_attempts(env.path, "k")
    assert [a.assessment_id for a in history] == ["old", "new"]
    with pytest.raises(ValueError):
        await env.memory.append_evidence(
            **(fields | {"is_independent": False}), assessment_id="invalid"
        )
    assert not await env.memory.list_scoring_attempts(env.path, "another")


async def test_skip_and_timeout(env):
    q = await create(env, kind="diagnostic", question="diagnostic_probe")
    env.fake.outputs = [TimeoutError(), review(intent="skip", verdict="incorrect")]
    first = await env.evaluator.evaluate_conversational_response(q, "reply")
    assert first.verdict == "ungraded"
    second = await env.evaluator.evaluate_conversational_response(q, "skip")
    assert second.verdict == "ungraded" and second.user_intent == "skip"
    snapshot = await env.courses.get_path(env.path)
    assert snapshot.session.interaction_state == "idle" and snapshot.active_quiz is None
    assert snapshot.kp_states[0].state_version == 1


async def test_cancel_releases_claim(env):
    await create(env, question="short_answer")
    env.fake.resume.clear()
    task = asyncio.create_task(env.evaluator.evaluate_quiz_submission("q", "r", "text"))
    async with asyncio.timeout(5):
        await env.fake.entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert (await env.repo.get_quiz("q")).status == "awaiting_input"
    assert (
        await env.courses.get_path(env.path)
    ).session.interaction_state == "awaiting_quiz"
