"""Offline Track A planning and evidence integration."""

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError
from test_analytics_and_export import download, get_analytics, sql, turn
from test_analytics_and_export import env as env  # noqa: PLC0414 - shared pytest fixture
from test_closed_loop_api import choice_quiz, post_turn
from test_domain_dag import module

from app.domain.learner_model import build_micro_plan, select_zpd_difficulty
from app.domain.models import (
    KPState,
    LearnerProfile,
    MicroPlan,
    PedagogicalDecision,
    PolicyConstraints,
)
from app.domain.models import TeachingAction as A
from app.engine import planner

NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    "theta,expected",
    [
        (-2, "easy"),
        (0, "easy"),
        (0.6, "easy"),
        (1.1, "medium"),
        (1.4, "medium"),
        (1.6, "hard"),
        (2, "hard"),
    ],
)
def test_zpd_nearest_probability(theta, expected):
    profile = LearnerProfile(ability_theta=theta, independent_eval_count=3)
    state = KPState(kp_id="k")
    assert select_zpd_difficulty(profile, state)[0] == expected
    assert planner.difficulty(profile, state) == select_zpd_difficulty(profile, state)


def test_zpd_support_and_priority():
    p = LearnerProfile()
    state = KPState(kp_id="k", cognitive={"p_mastery": 0.819})
    assert planner.difficulty(p, state) == ("easy", "high")
    assert planner.difficulty(p, state, 0.45) == ("easy", "medium")
    state.cognitive["p_mastery"] = 0.82
    assert planner.difficulty(p, state) == ("hard", "low")
    assert planner.difficulty(p, state, 0.9) == ("hard", "medium")
    state.cognitive.clear()
    state.mastery_score = 0.8
    assert planner.difficulty(p, state)[0] == "hard"
    state.consecutive_failures = 2
    assert planner.difficulty(LearnerProfile(ability_theta=2), state, 0.9) == (
        "easy",
        "high",
    )


@pytest.mark.parametrize("kind", ["memory", "concept", "procedure", "design"])
def test_plan_evidence_and_level(kind):
    kp = module(("k", [])).knowledge_points[0].model_copy(update={"type": kind})
    state = KPState(kp_id=kp.id)
    p = LearnerProfile()
    plan = build_micro_plan(kp, state, p, NOW)
    assert plan.kp_id == kp.id and plan.updated_at == NOW.isoformat()
    assert plan.steps[0] == A.EXPLAIN_CONCEPT
    assert (A.FEYNMAN_RETELL in plan.steps) == (kind in ("concept", "design"))
    assert len(plan.steps) in (2, 3) and A.POP_QUIZ in plan.steps
    p.effective_level = "advanced"
    assert build_micro_plan(kp, state, p, NOW).steps[0] == A.DIAGNOSE_PROBE
    state.learning_stage = "practiced_independent"
    state.qualitative_verified = True
    assert build_micro_plan(kp, state, p, NOW).steps == [A.POP_QUIZ, A.ADVANCE_NEXT]
    state.consecutive_failures = 2
    state.rescue_explain_used = True
    assert build_micro_plan(kp, state, p, NOW).steps[0] == A.POP_QUIZ
    state.learning_stage = "mastered"
    assert len(build_micro_plan(kp, state, p, NOW).steps) == 2


@pytest.mark.parametrize(
    "kind,second", [("concept", A.ADVANCE_NEXT), ("design", A.POP_QUIZ)]
)
def test_plan_respects_missing_quantitative_evidence(kind, second):
    kp = module(("k", [])).knowledge_points[0].model_copy(update={"type": kind})
    state = KPState(
        kp_id=kp.id,
        learning_stage="practiced_independent",
        independent_application_successes=1,
        mastery_score=0.55,
    )
    plan = build_micro_plan(kp, state, LearnerProfile(), NOW)
    assert plan.steps[:2] == [A.FEYNMAN_RETELL, second]
    assert not state.qualitative_verified


@pytest.mark.parametrize("length", [0, 4])
def test_plan_bounds(length):
    with pytest.raises(ValidationError):
        MicroPlan(kp_id="k", updated_at=NOW.isoformat(), steps=[A.POP_QUIZ] * length)


async def test_illegal_suggestion_never_authorizes_advance():
    p = LearnerProfile(
        micro_plan=MicroPlan(
            kp_id="k", steps=[A.ADVANCE_NEXT, A.POP_QUIZ], updated_at=NOW.isoformat()
        )
    )
    client = AsyncMock()
    client.complete_json.return_value = (
        PedagogicalDecision(action=A.ADVANCE_NEXT, rationale="跳过"),
        None,
    )
    rules = PolicyConstraints(
        allowed_actions=[A.EXPLAIN_CONCEPT, A.DIAGNOSE_PROBE],
        recommended_action=A.EXPLAIN_CONCEPT,
    )
    result = await planner.plan(
        client, "t", p, KPState(kp_id="k"), rules, {}, None, user_message="继续"
    )
    assert result.decision.action == A.EXPLAIN_CONCEPT
    payload = json.loads(client.complete_json.call_args.args[0][-1]["content"])
    assert (
        payload["planner_summary"]["learner_model"]["micro_plan"]["steps"][0]
        == A.ADVANCE_NEXT
    )
    assert payload["allowed_actions"] == rules.allowed_actions


def profile(env):
    return json.loads(sql(env, "SELECT learner_profile_json FROM sessions")[0][0])


async def test_plan_refresh_and_executor(env):
    sql(
        env,
        "UPDATE sessions SET learner_profile_json=json_set(learner_profile_json,'$.micro_plan',json(?))",
        json.dumps(
            {"kp_id": "old", "steps": ["ADVANCE_NEXT"], "updated_at": "2001-01-01"}
        ),
    )
    env.fake.json_calls.clear()
    await turn(env, A.EXPLAIN_CONCEPT)
    assert not env.fake.json_calls
    current = profile(env)["micro_plan"]
    assert current["kp_id"] == "kp_1" and current["steps"] == [
        A.EXPLAIN_CONCEPT,
        A.FEYNMAN_RETELL,
        A.POP_QUIZ,
    ]
    assert json.loads(env.fake.stream_calls[-1][-1]["content"])["micro_plan"] == current
    await turn(env, A.EXPLAIN_CONCEPT)
    assert profile(env)["micro_plan"]["steps"][0] == A.FEYNMAN_RETELL
    sql(
        env,
        "UPDATE kp_states SET learning_stage='mastered',qualitative_verified=1,mastery_score=1 WHERE kp_id='kp_1'",
    )
    await turn(env, A.ADVANCE_NEXT)
    assert profile(env)["micro_plan"]["kp_id"] == "kp_2"


@pytest.mark.parametrize("answer,calibration", [("A", 1.0), ("B", 0.0)])
async def test_claim_evaluation_and_export(env, answer, calibration):
    await turn(env, A.EXPLAIN_CONCEPT)
    sql(
        env,
        """UPDATE sessions SET learner_profile_json=json_set(learner_profile_json,
        '$.ability_theta',.24,'$.independent_eval_count',1,'$.prior_knowledge','PRIVATE_PROFILE')""",
    )
    env.fake.json_calls.clear()
    env.fake.json_outputs = [
        {
            "student_intent": "claim_understood",
            "action": "POP_QUIZ",
            "rationale": "检验理解",
        },
        choice_quiz(),
    ]

    async def claim():
        _, events = await post_turn(
            env.client,
            env.sid,
            request_id="claim",
            intent="message",
            content="我已经懂了",
        )
        assert events[-1][0] == "done"
        return events[2][1]["quiz"]["quiz_id"]

    qid = await claim()
    assert await claim() == qid
    assert len(env.fake.json_calls) == 2
    payload = json.loads(env.fake.json_calls[0]["messages"][-1]["content"])
    model = payload["planner_summary"]["learner_model"]
    assert model == {
        "declared_level": "beginner",
        "effective_level": "beginner",
        "ability_theta": 0.24,
        "bkt_p_mastery": None,
        "scaffold_dependency": 0,
        "dominant_error_type": None,
        "metacognitive_calibration": None,
        "micro_plan": profile(env)["micro_plan"],
    }
    assert "PRIVATE_PROFILE" not in str(payload)
    assert sql(
        env,
        """SELECT count(*) FROM learning_evidence WHERE evidence_type='dialogue_signal'
             AND json_extract(payload_json,'$.event')='claim_understood'""",
    ) == [(1,)]
    before = await get_analytics(env)
    assert before["learner_diagnostics"]["metacognitive_calibration"] is None
    assert before["kp_snapshots"][0]["bkt_p_mastery"] is None
    assert before["turn_timeline"][-1]["student_intent"] == "claim_understood"
    result = await env.client.post(
        f"/api/v1/quizzes/{qid}/submit", json={"answer": answer, "request_id": "answer"}
    )
    assert result.status_code == 200
    analytics = await get_analytics(env)
    assert analytics["learner_diagnostics"]["metacognitive_calibration"] == calibration
    assert (
        analytics["kp_snapshots"][0]["bkt_p_mastery"]
        == result.json()["kp_state"]["bkt_p_mastery"]
    )
    if calibration:
        sql(
            env,
            """UPDATE sessions SET learner_profile_json=json_set(learner_profile_json,
            '$.level_transitions[0].reason','api_key=PRIVATE_TEST_VALUE')""",
        )
        analytics = await get_analytics(env)
        assert "PRIVATE_TEST_VALUE" not in str(analytics)
    response = await download(env, "json")
    package = response.json()
    assert (
        package["analytics"]["learner_diagnostics"] == analytics["learner_diagnostics"]
    )
    events = [row["event"] for row in package["evidence_timeline"]]
    assert events.count("claim_understood") == 1
    assert events.count("level_adjusted") == int(calibration)
    for key in (
        "PRIVATE_",
        "SECRET_",
        "rubric",
        "expected_answer",
        "raw_text",
        "api_key",
        "micro_plan",
    ):
        assert key not in response.text
