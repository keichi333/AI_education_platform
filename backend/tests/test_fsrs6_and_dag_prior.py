import json
import math
from datetime import UTC, datetime, timedelta

import pytest
from test_analytics_and_export import env as env  # noqa: PLC0414 - shared pytest fixture
from test_analytics_and_export import quiz, sql, turn
from test_domain_dag import module
from test_track_c_memory_profiles_outline import BASE, preview

from app.domain.learner_model import (
    compute_dag_prior,
    initial_cognitive_state,
    propagate_dag_priors,
    update_bkt,
)
from app.domain.models import (
    KnowledgeType,
    KPState,
    LearnerLevel,
    RetentionState,
    ReviewStrategyId,
    TeachingAction,
    Verdict,
)
from app.domain.scheduler import (
    _curve_params,
    _interval,
    initial_retention,
    project_retention_public,
    rescale_desired_retention,
    retrievability,
    schedule_review,
)

NOW = datetime(2026, 1, 1, tzinfo=UTC)
DAY = timedelta(days=1)
KIND = KnowledgeType.CONCEPT
LEVEL = LearnerLevel.BEGINNER


@pytest.mark.parametrize("decay", [None, 0.1542, 0.35, 1.0])
def test_curve_and_inverse(decay):
    state = initial_retention(KIND, NOW)
    assert state.algorithm == "fsrs6" and state.fsrs_decay == 0.1542
    state.fsrs_decay = decay
    s = state.stability_days
    assert retrievability(state, NOW + DAY * s) == pytest.approx(0.9, abs=1e-9)
    for target in (0.9, 0.8, 0.95):
        days = _interval(
            s, target, ReviewStrategyId.DAILY_LONG_TERM, KIND, *_curve_params(state)
        )
        if target == 0.9:
            assert days == s
        assert retrievability(state, NOW + DAY * days) == pytest.approx(
            target, abs=1e-9
        )


@pytest.mark.parametrize("algorithm", ["fsrs5", "v3_srs"])
def test_legacy_projection_and_upgrade(algorithm):
    raw = {
        "algorithm": algorithm,
        "difficulty": 0.4,
        "stability_days": 4,
        "retrievability": 1,
        "last_review_at": NOW.isoformat(),
        "review_count": 3,
        "lapse_count": 1,
    }
    now = NOW + DAY * 2
    public = project_retention_public(raw, KPState(kp_id="k"), now)
    assert public.retrievability == round((1 + 19 / 81 * 0.5) ** -0.5, 6)
    assert "fsrs_decay" not in public.model_dump()
    old = RetentionState.model_validate(raw)
    scaled = rescale_desired_retention(old, KIND, 0.95, now)
    reviewed = schedule_review(old, KIND, Verdict.CORRECT, now=now)
    for result in (scaled, reviewed):
        assert result.algorithm == "fsrs6" and result.fsrs_decay == 0.1542
    assert scaled.review_count == 3 and scaled.lapse_count == 1
    assert scaled.last_review_at == old.last_review_at and scaled.stability_days == 4
    assert reviewed.review_count == 4
    assert old.model_dump(exclude_unset=True) == raw


@pytest.mark.parametrize(
    "verdict,rating", [(Verdict.INCORRECT, 1), (Verdict.PARTIAL, 2)]
)
def test_same_session_damping_and_deadline(verdict, rating):
    ratios = []
    for s in (2, 100):
        state = schedule_review(None, KIND, Verdict.CORRECT, now=NOW)
        state.stability_days = s
        state.next_review_at = (NOW + timedelta(minutes=5)).isoformat()
        now = NOW + timedelta(hours=1)
        repeat = schedule_review(state, KIND, Verdict.CORRECT, now=now)
        assert (
            repeat.stability_days == s and repeat.next_review_at == state.next_review_at
        )
        missed = schedule_review(state, KIND, verdict, now=now)
        assert missed.next_review_at == state.next_review_at
        ratios.append(missed.stability_days / s)
        assert ratios[-1] == pytest.approx(
            math.exp(0.5425 * (rating - 3 + 0.0912)) * s**-0.0658
        )
    assert ratios[1] < ratios[0]


def test_direct_signals_only_and_no_false_credit():
    graph = module(("a", []), ("b", ["a"]), ("c", ["b"]))
    states = {k: KPState(kp_id=k) for k in "abc"}
    assert not propagate_dag_priors([graph], states, LEVEL, NOW)
    assert compute_dag_prior(graph.knowledge_points[0], states, LEVEL) == 0.15
    for p in (0.95, 0.05):
        states["a"].cognitive = {"observation_count": 1, "p_mastery": p}
        changes = propagate_dag_priors([graph], states, LEVEL, NOW)
        assert set(changes) == {"b"}
        b = changes["b"]
        assert b.cognitive["p_mastery"] == pytest.approx(0.15 + 0.3 * (p - 0.15))
        assert b.cognitive["observation_count"] == 0
        assert b.model_copy(update={"cognitive": {}}) == KPState(kp_id="b")
        assert not propagate_dag_priors([graph], states | changes, LEVEL, NOW)
        states.update(changes)


def test_mixed_prerequisites_and_protected_nodes():
    graph = module(("b", ["a", "x", "y", "z"]))
    states = {
        "a": KPState(
            kp_id="a", pre_mastered=True, learning_stage="mastered", mastery_score=1
        ),
        "x": KPState(kp_id="x", learning_stage="mastered", mastery_score=0.85),
        "y": KPState(kp_id="y"),
    }
    assert compute_dag_prior(graph.knowledge_points[0], states, LEVEL) == pytest.approx(
        0.345
    )
    for fields in (
        {"learning_stage": "mastered"},
        {"pre_mastered": True},
        {"cognitive": {"observation_count": 1, "p_mastery": 0.9}},
        {"cognitive": {"observation_count": 0, "p_mastery": 0.344}},
    ):
        states["b"] = KPState(kp_id="b", **fields)
        assert not propagate_dag_priors([graph], states, LEVEL, NOW)


@pytest.mark.parametrize("prior,bounded", [(0, 0.08), (0.33, 0.33), (1, 0.70)])
def test_initial_prior_override(prior, bounded):
    initial = initial_cognitive_state(KIND, LEVEL, NOW, prior_override=prior)
    assert initial.p_mastery == bounded

    def observe(state, override):
        return update_bkt(
            state,
            KIND,
            LEVEL,
            Verdict.CORRECT,
            is_independent=True,
            now=NOW,
            prior_override=override,
        )

    assert observe(None, prior) == observe(initial, 0.15)


def assert_stored_prior(env, path_id, expected):
    (row,) = sql(
        env,
        """SELECT cognitive_json,mastery_score,learning_stage,independent_attempts,
        qualitative_verified,state_version FROM kp_states WHERE path_id=? AND kp_id='kp_2'""",
        path_id,
    )
    belief = json.loads(row[0])
    assert belief["p_mastery"] == pytest.approx(expected)
    assert belief["observation_count"] == 0
    assert row[1:] == (0.0, "not_started", 0, 0, 1)


async def test_commit_path_prior(env):
    draft = await preview(env)
    response = await env.client.post(
        BASE + "/commit-path", json=draft | {"pre_mastered_kp_ids": ["kp_1"]}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["kp_states"][1]["bkt_p_mastery"] == pytest.approx(0.33)
    assert_stored_prior(env, body["mastery_path"]["id"], 0.33)


async def test_grade_refreshes_child_prior(env):
    await turn(env, TeachingAction.EXPLAIN_CONCEPT)
    await quiz(env, "A")
    raw = sql(env, "SELECT cognitive_json FROM kp_states WHERE kp_id='kp_1'")[0][0]
    parent = json.loads(raw)
    assert parent["observation_count"] == 1 and parent["p_mastery"] > 0.15
    assert_stored_prior(env, env.pid, 0.15 + 0.30 * (parent["p_mastery"] - 0.15))
