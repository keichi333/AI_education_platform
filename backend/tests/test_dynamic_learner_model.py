"""Offline V4 migration, learning estimates and scheduling contracts."""

import json
import math
from datetime import timedelta

import pytest
from test_closed_loop_api import review_json
from test_remediation_stack import chain, save
from test_srs_scheduler import NOW, quiz, rows, stored, turn
from test_srs_scheduler import env as env  # noqa: PLC0414 - shared pytest fixture

from app.domain.learner_model import (
    build_learner_diagnostics,
    initial_cognitive_state,
    update_ability_and_level,
    update_bkt,
)
from app.domain.models import KnowledgeType as K
from app.domain.models import (
    KPState,
    LearnerProfile,
    RetentionState,
    ReviewStrategyId,
    TeachingAction,
)
from app.domain.scheduler import (
    get_review_strategy,
    rescale_desired_retention,
    retrievability,
    schedule_review,
)
from app.storage import migrations
from app.storage.course_repo import CourseRepository, load_path
from app.storage.database import connect_database


async def test_upgrade_v3(monkeypatch):
    async with connect_database(":memory:") as db:
        with monkeypatch.context() as patch:
            patch.setattr(migrations, "_MIGRATIONS", migrations._MIGRATIONS[:3])
            assert await migrations.run_migrations(db) == 3
        course = await save(CourseRepository(":memory:", db), chain())
        await db.execute(
            """UPDATE sessions SET learner_profile_json='{"learner_level":"advanced"}'"""
        )
        await db.execute(
            """UPDATE kp_states SET retention_json='{"desired_retention":0.94}'"""
        )
        before = await db.execute_fetchall("SELECT * FROM kp_states ORDER BY kp_id")
        assert await migrations.run_migrations(db) == 6
        assert await migrations.run_migrations(db) == 6
        after = await db.execute_fetchall("SELECT * FROM kp_states ORDER BY kp_id")
        assert [dict(r) for r in after] == [
            dict(r) | {"cognitive_json": "{}"} for r in before
        ]
        path = await load_path(db, course.mastery_path.id)
        assert (
            path.session.effective_level == "advanced"
            and path.session.ability_theta == 0.6
        )
        assert path.desired_retention == 0.94


@pytest.mark.parametrize(
    "kind,transit,slip,guess",
    [
        (K.MEMORY, 0.22, 0.10, 0.22),
        (K.CONCEPT, 0.20, 0.10, 0.18),
        (K.PROCEDURE, 0.18, 0.12, 0.15),
        (K.DESIGN, 0.15, 0.12, 0.12),
    ],
)
def test_bkt(kind, transit, slip, guess):
    start = initial_cognitive_state(kind, "beginner", NOW)
    assert (start.p_mastery, start.p_transit, start.p_slip, start.p_guess) == (
        0.15,
        transit,
        slip,
        guess,
    )

    def apply(state, verdict, independent=True):
        return update_bkt(
            state, kind, "beginner", verdict, is_independent=independent, now=NOW
        )

    first = apply(start, "correct")
    second = apply(first, "correct")
    wrong = apply(first, "incorrect")
    assert wrong.p_mastery < first.p_mastery < second.p_mastery
    assert apply(first, "partial").p_mastery == pytest.approx(
        (wrong.p_mastery + second.p_mastery) / 2
    )
    assert start.observation_count == 0 and second.observation_count == 2
    assert apply(first, "ungraded") is first
    assert apply(start, "correct", False).p_mastery == 0.18
    assert apply(second, "correct", False).p_mastery == 0.45
    assert apply(start, "incorrect", False) is start


def test_ability_hysteresis_and_limits():
    def step(p, v, independent=True):
        return update_ability_and_level(p, v, is_independent=independent, now=NOW)[0]

    p = LearnerProfile(ability_theta=0.24)
    p = step(p, "correct")
    assert p.ability_theta > 0.25 and p.effective_level == "beginner"
    p = step(p, "correct")
    assert p.effective_level == "intermediate"
    p = step(p, "incorrect")
    assert p.effective_level == "intermediate"
    assert step(p, "correct", False) == p
    assert step(p, "incorrect", False).ability_theta == pytest.approx(
        p.ability_theta - 0.15
    )
    assert step(p, "ungraded") == p
    p = LearnerProfile()
    for _ in range(3):
        for verdict, level, bound in [
            ("correct", "advanced", 2),
            ("incorrect", "beginner", -2),
        ]:
            for _ in range(60):
                p = step(p, verdict)
            assert p.effective_level == level and p.ability_theta == bound
    assert p.learner_level == "beginner" and len(p.level_transitions) == 10
    assert [t.to_level for t in p.level_transitions[-4:]] == [
        "intermediate",
        "advanced",
        "intermediate",
        "beginner",
    ]


def test_diagnostics():
    states = {"a": KPState(kp_id="a", independent_attempts=3, assisted_attempts=1)}

    def event(kind, **payload):
        return {
            "kp_id": "a",
            "evidence_type": kind,
            "payload_json": json.dumps(payload),
        }

    claim = event("dialogue_signal", event="claim_understood")
    error = event("evaluation_record", verdict="incorrect", error_type="structural")
    assert (
        build_learner_diagnostics(
            LearnerProfile(), states, [claim]
        ).metacognitive_calibration
        is None
    )
    d = build_learner_diagnostics(
        LearnerProfile(),
        states,
        [
            claim,
            event("behavior_signal", block_id="lab"),
            error,
            error,
            event("behavior_signal", event="hint_used"),
            event("behavior_signal", event="diagram_click"),
            event("evaluation_record", verdict="partial", error_type="application"),
            claim,
            error | {"voided": 1},
            event("evaluation_record", verdict="correct"),
        ],
    )
    assert d.scaffold_dependency == 0.25 and d.visual_engagement_count == 2
    assert d.dominant_error_type == "structural"
    assert d.error_distribution == {"structural": 2, "application": 1}
    assert d.metacognitive_calibration == 0.5


def test_fsrs_curve_weights_and_legacy():
    first = schedule_review(None, K.CONCEPT, "correct", now=NOW)
    assert first.stability_days == 2.3065
    assert first.fsrs_difficulty == pytest.approx(7.4133 - math.exp(1.6668))
    assert retrievability(first, NOW + timedelta(days=2.3065)) == pytest.approx(0.9)
    repeat = schedule_review(
        first, K.CONCEPT, "correct", now=NOW + timedelta(hours=5, minutes=59)
    )
    assert (
        repeat.stability_days == first.stability_days
        and repeat.next_review_at == first.next_review_at
    )
    legacy = RetentionState.model_validate(
        {
            "stability_days": 3,
            "difficulty": 0.4,
            "retrievability": 1,
            "last_review_at": NOW.isoformat(),
            "review_count": 1,
        }
    )
    scaled = rescale_desired_retention(legacy, K.CONCEPT, 0.9, NOW)
    assert scaled.fsrs_difficulty == pytest.approx(4.6)
    assert scaled.next_review_at == (NOW + timedelta(days=3)).isoformat()
    later = schedule_review(legacy, K.CONCEPT, "correct", now=NOW + timedelta(days=3))
    assert later.stability_days == pytest.approx(
        3 * (1 + math.exp(1.8722) * 6.4 * 3 ** (-0.1666) * math.expm1(0.0796))
    )
    assert later.algorithm == "fsrs6" and 0 <= later.difficulty <= 1


@pytest.mark.parametrize(
    "strategy,kind,target,multiplier",
    [
        ("daily_long_term", K.MEMORY, 0.90, 1),
        ("exam_sprint", K.DESIGN, 0.95, 0.65),
        ("science_reasoning", K.CONCEPT, 0.88, 1.15),
        ("science_reasoning", K.PROCEDURE, 0.88, 1.15),
        ("memory_intensive", K.MEMORY, 0.92, 0.8),
        ("memory_intensive", K.CONCEPT, 0.92, 1),
    ],
)
def test_preset_intervals(strategy, kind, target, multiplier):
    state = schedule_review(
        None, kind, "correct", now=NOW, strategy_id=ReviewStrategyId(strategy)
    )
    assert state.desired_retention == target
    assert (
        state.next_review_at
        == (
            NOW
            + timedelta(
                days=2.3065
                * (target ** (-1 / 0.1542) - 1)
                / (0.9 ** (-1 / 0.1542) - 1)
                * multiplier
            )
        ).isoformat()
    )


async def test_probe_updates_estimates_without_mastery_credit(env):
    rows(env, "UPDATE kp_states SET consecutive_explains=2 WHERE kp_id='kp_1'")
    await turn(env, TeachingAction.EXPLAIN_CONCEPT)
    env.fake.json_outputs = [review_json()]
    await turn(env, TeachingAction.EXPLAIN_CONCEPT, "我的回答")
    path = (await env.client.get(env.path)).json()
    state = path["kp_states"][0]
    assert state["bkt_p_mastery"] > 0.15 and path["session"]["ability_theta"] > -0.6
    assert state["independent_attempts"] == 0 and state["retention"] is None


async def test_grading_and_level_log(env):
    await turn(env, TeachingAction.EXPLAIN_CONCEPT)
    rows(
        env,
        """UPDATE sessions SET learner_profile_json=json_set(learner_profile_json,
             '$.ability_theta',0.24,'$.independent_eval_count',1)""",
    )
    state = await quiz(env)
    assert 0.45 < state["bkt_p_mastery"] < 1
    session = (await env.client.get(env.path)).json()["session"]
    assert (
        session["effective_level"] == "intermediate"
        and session["learner_level"] == "beginner"
    )
    assert session["ability_theta"] > 0.25
    profile = json.loads(rows(env, "SELECT learner_profile_json FROM sessions")[0][0])
    assert profile["independent_eval_count"] == 2
    assert profile["level_transitions"] == session["diagnostics"]["level_transitions"]
    logs = rows(
        env,
        """SELECT payload_json FROM learning_evidence WHERE evidence_type='intervention_log'
                    AND json_extract(payload_json,'$.event')='level_adjusted'""",
    )
    assert len(logs) == 1
    assert json.loads(logs[0][0]) == {
        "event": "level_adjusted",
        **profile["level_transitions"][0],
    }
    assisted = await quiz(env, assisted=True)
    assert assisted["bkt_p_mastery"] == 0.45
    updated = (await env.client.get(env.path)).json()["session"]
    assert updated["ability_theta"] == session["ability_theta"]
    assert updated["diagnostics"]["scaffold_dependency"] == 0.5


async def test_review_settings(env):
    for body in (
        {},
        {"strategy_id": None},
        {"strategy_id": "other"},
        {"desired_retention": 0.999},
    ):
        assert (await env.client.post(env.settings, json=body)).status_code == 422
    await env.client.post(env.settings, json={"strategy_id": "exam_sprint"})
    await turn(env, TeachingAction.EXPLAIN_CONCEPT)
    await quiz(env)
    assert stored(env)["strategy_id"] == "exam_sprint"
    evidence = rows(env, "SELECT * FROM learning_evidence")
    deadlines = set()
    for strategy in ReviewStrategyId:
        result = (
            await env.client.post(env.settings, json={"strategy_id": strategy})
        ).json()
        assert result == (await env.client.get(env.queue)).json()
        assert result["strategy_id"] == strategy
        assert (
            result["desired_retention"]
            == get_review_strategy(strategy).desired_retention
        )
        assert len(result["available_strategies"]) == 4
        deadlines.add(stored(env)["next_review_at"])
    assert len(deadlines) == 4
    await env.client.post(
        env.settings, json={"strategy_id": "exam_sprint", "desired_retention": 0.8}
    )
    assert stored(env)["desired_retention"] == 0.8
    await env.client.post(env.settings, json={"desired_retention": 0.91})
    assert stored(env)["strategy_id"] == "exam_sprint"
    assert rows(env, "SELECT * FROM learning_evidence") == evidence
