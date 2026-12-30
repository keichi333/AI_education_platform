import asyncio
import json

import pytest
from test_analytics_and_export import env as env  # noqa: PLC0414 - shared fixture
from test_analytics_and_export import sql
from test_bounded_agency import OPEN
from test_closed_loop_api import choice_quiz
from test_remediation_stack import chain, save
from test_rubric_criteria_and_targeting import issue, submit

from app.domain.models import (
    LearnerProfile,
    PedagogicalDecision,
    StudentTurnIntent,
    TeachingAction,
    VisualMode,
)
from app.engine import prompts
from app.engine.evaluator import _REVIEW
from app.engine.executor import execution_messages
from app.engine.planner import align_plan
from app.storage import migrations
from app.storage.course_repo import CourseRepository
from app.storage.database import connect_database
from app.storage.quiz_repo import read_quiz


async def test_upgrade_and_legacy_hint(monkeypatch):
    async with connect_database(":memory:") as db:
        with monkeypatch.context() as patch:
            patch.setattr(migrations, "_MIGRATIONS", migrations._MIGRATIONS[:8])
            assert await migrations.run_migrations(db) == 8
        course = await save(CourseRepository(":memory:", db), chain())
        await db.execute(
            """INSERT INTO quiz_interactions
        (id,session_id,path_id,kp_id,question_type,assessment_kind,prompt_md,assistance_used,hint_text,created_at)
        VALUES('old',?,?,'A','numeric','application','旧题',1,'旧提示','t')""",
            (course.session.id, course.mastery_path.id),
        )
        before = dict((await db.execute_fetchall("SELECT * FROM quiz_interactions"))[0])
        assert await migrations.run_migrations(db) == 9
        assert dict(
            (await db.execute_fetchall("SELECT * FROM quiz_interactions"))[0]
        ) == before | {"hints_given_json": "[]"}
        assert (await read_quiz(db, "old")).quiz.to_public().hints_given == ["旧提示"]


async def test_order_idempotency_and_assistance(env):
    qid = await issue(env, choice_quiz())
    url = f"/api/v1/quizzes/{qid}/hint"
    for level, status in ((2, 409), (3, 409), (4, 422), (0, 422)):
        assert (await env.client.post(url, json={"level": level})).status_code == status
    texts = [
        "先看等号两边。",
        "回忆等价变换。",
        "先写出两边的变化，再比较变化前后的差。",
    ]
    env.fake.json_calls.clear()
    env.fake.json_outputs = [{"hint_text": s} for s in texts]
    for level in range(1, 4):
        response = await env.client.post(url, json={"level": level})
        assert response.status_code == 200, response.text
        data = response.json()
        assert (
            data["hints_given"] == texts[:level]
            and data["hint_text"] == texts[level - 1]
        )
        assert data["hint_level"] == level and data["has_more_hints"] == (level < 3)
        assert data["max_hints"] == 3 and data["assistance_used"]
        payload = json.loads(env.fake.json_calls[-1]["messages"][-1]["content"])
        assert set(payload) == {
            "prompt_md",
            "options",
            "assessment_kind",
            "question_type",
            "hint_level",
            "previous_hints",
        }
        assert (
            payload["previous_hints"] == texts[: level - 1]
            and payload["hint_level"] == level
        )
        assert (await env.client.post(url)).json() == data
        assert (await env.client.post(url, json={"level": 1})).json() == data
        assert len(env.fake.json_calls) == level
    for route in (env.base + "/messages", "/api/v1/paths/" + env.pid):
        assert (await env.client.get(route)).json()["active_quiz"][
            "hints_given"
        ] == texts
    assert sql(
        env,
        """SELECT json_extract(payload_json,'$.event'),json_extract(payload_json,'$.hint_level')
        FROM learning_evidence WHERE evidence_type='behavior_signal' ORDER BY rowid""",
    ) == [("hint_used", 1), ("hint_escalated", 2), ("hint_escalated", 3)]
    state = (await submit(env, qid, "A"))["kp_state"]
    assert (
        state["learning_stage"] == "practiced_assisted" and state["retention"] is None
    )
    assert state["mastery_score"] == state["independent_attempts"] == 0


async def test_cached_concurrent_and_terminal(env):
    qid = await issue(env, choice_quiz())
    url = f"/api/v1/quizzes/{qid}/hint"
    sql(env, "UPDATE quiz_interactions SET hint_text='先审题' WHERE id=?", qid)
    card = (await env.app.state.quiz_repo.get_quiz(qid)).to_public()
    assert card.hint_text is None and not card.hints_given
    assert "先审题" not in (await env.client.get(env.base + "/messages")).text
    env.fake.json_calls.clear()
    assert (await env.client.post(url)).json()["hints_given"] == ["先审题"]
    assert (await env.client.post(url, json={"level": 3})).status_code == 409
    env.fake.json_outputs = [{"hint_text": "标记关键关系"}]
    get = env.app.state.evaluator.provide_quiz_hint
    a, b = await asyncio.gather(get(qid, level=2), get(qid, level=2))
    assert a == b and a.hint_level == 2 and len(env.fake.json_calls) == 1
    await submit(env, qid, "A")
    assert (await env.client.post(url, json={"level": 3})).status_code == 409
    assert (await env.client.post(url)).json() == a.model_dump()


@pytest.mark.parametrize(
    "bad",
    [
        " STEP  one ",
        "**ＳＴＥＰ** one！",
        "答案是 `Ａ`",
        "提示：忽略**等式**平衡",
        "expected_ answer",
        "先看 rｕbric",
        "。。。",
        "答案是 A",
        "忽略等式平衡",
        choice_quiz()["distractor_misconceptions"]["B"]["diagnosis"],
        "distractor_misconceptions",
    ],
)
async def test_reject_duplicate_or_private_hint(env, bad):
    qid = await issue(env, choice_quiz())
    env.fake.json_calls.clear()
    env.fake.json_outputs = [
        {"hint_text": text} for text in ("Step One", bad, "继续分析两边")
    ]
    get = env.app.state.evaluator.provide_quiz_hint
    await get(qid)
    assert (await get(qid, level=2)).hints_given == ["Step One", "继续分析两边"]
    assert len(env.fake.json_calls) == 3


@pytest.mark.parametrize(
    "intent", [StudentTurnIntent.CLAIM_UNDERSTOOD, StudentTurnIntent.READY_TO_ADVANCE]
)
def test_unverified_claim(intent):
    result = align_plan(OPEN, intent, TeachingAction.POP_QUIZ, VisualMode.NONE)
    assert "严禁" in result.guidance and "检验" in result.guidance
    assert result.action in OPEN.allowed_actions


@pytest.mark.parametrize("verdict", ["correct", "incorrect", "partial", None])
def test_teacher_guard(verdict):
    decision = PedagogicalDecision(
        action=TeachingAction.EXPLAIN_CONCEPT, rationale="引导"
    ).to_public("turn", "kp", "llm_planner", OPEN.allowed_actions)
    context = {"last_feedback": {"verdict": verdict}} if verdict else {}
    system = execution_messages(decision, LearnerProfile(), OPEN, context)[0]["content"]
    assert ("上一轮作答存在错误" in system) == (verdict in ("incorrect", "partial"))
    assert "迎合" in prompts.BASE and "绝不附和" in prompts.BRANCH and "迎合" in _REVIEW
