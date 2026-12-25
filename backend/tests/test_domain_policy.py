from itertools import product

import pytest

from app.domain.dag import compute_course_progress
from app.domain.mastery import (
    apply_evaluation_update,
    apply_exposure_update,
    apply_probe_update,
    is_kp_mastered,
)
from app.domain.models import (
    AttemptRecord,
    KnowledgePoint,
    KnowledgeType,
    KPState,
    LearningModule,
    LearningStage,
    SessionInteractionState,
)
from app.domain.models import TeachingAction as Action
from app.domain.policy import compute_policy_constraints, select_next_kp


def point(key, kind="concept", refs=()):
    return KnowledgePoint(
        id=key,
        name=key,
        type=kind,
        summary="s",
        mastery_criteria="c",
        source_chunk_ids=["source"],
        prerequisite_ids=list(refs),
    )


def path(*nodes):
    return [
        LearningModule(
            id="m", name="n", order=1, objective="o", knowledge_points=list(nodes)
        )
    ]


def policy(state, interaction="idle", strategy="teach_first"):
    kp = point("a")
    return compute_policy_constraints(
        kp, state, path(kp), {"a": state}, interaction, strategy
    )


@pytest.mark.parametrize(
    "interaction", [s for s in SessionInteractionState if s != "idle"]
)
def test_runtime_lock(interaction):
    result = policy(KPState(kp_id="a"), interaction)
    assert result.allowed_actions == [] and result.recommended_action is None
    assert result.course_completed == (interaction == "completed")


def test_retell_then_application_completes_course():
    kp = point("a")
    state = apply_exposure_update(KPState(kp_id="a"))
    state = apply_evaluation_update(kp, state, [], "feynman", "correct", True)
    assert policy(state).recommended_action == Action.POP_QUIZ
    record = AttemptRecord(
        assessment_id="q",
        assessment_kind="application",
        verdict="correct",
        is_independent=True,
        is_scoring_evidence=True,
    )
    state = apply_evaluation_update(kp, state, [record], "application", "correct", True)
    assert policy(state).course_completed
    assert select_next_kp(path(kp), {"a": state}) is None


def test_cold_start_probe_and_evidence_gap():
    start = KPState(kp_id="a")
    assert policy(start).recommended_action == Action.EXPLAIN_CONCEPT
    assert (
        policy(start, strategy="probe_first").recommended_action
        == Action.DIAGNOSE_PROBE
    )
    probed = apply_probe_update(start)
    assert probed.probe_count == probed.turns_spent == 1 and start.probe_count == 0
    assert (
        Action.DIAGNOSE_PROBE
        not in policy(probed, strategy="probe_first").allowed_actions
    )
    explained = apply_exposure_update(apply_exposure_update(probed))
    assert policy(explained).recommended_action == Action.FEYNMAN_RETELL
    assert Action.EXPLAIN_CONCEPT not in policy(explained).allowed_actions
    explained.qualitative_verified = True
    result = policy(explained)
    assert (
        result.recommended_action == Action.POP_QUIZ
        and result.assessment_kind == "application"
    )
    assert Action.FEYNMAN_RETELL not in result.allowed_actions


def test_rescue_conflict_and_prerequisite_priority():
    state = KPState(
        kp_id="a",
        learning_stage="covered",
        consecutive_explains=2,
        consecutive_failures=2,
        turns_spent=8,
    )
    result = policy(state)
    assert result.recommended_action == Action.EXPLAIN_CONCEPT
    assert any("暂缓" in s for s in result.mandatory_guidance)
    rescued = apply_exposure_update(state)
    assert rescued.rescue_explain_used and not state.rescue_explain_used
    assert policy(rescued).recommended_action == Action.POP_QUIZ
    assert Action.EXPLAIN_CONCEPT not in policy(rescued).allowed_actions
    kp = point("a", refs=["b"])
    result = compute_policy_constraints(
        kp, state, path(kp, point("b")), {"a": state, "b": KPState(kp_id="b")}, "idle"
    )
    assert result.allowed_actions == [
        Action.REMEDIATE_PREREQ,
        Action.EXPLAIN_CONCEPT,
        Action.POP_QUIZ,
    ]
    assert result.recommended_action == Action.REMEDIATE_PREREQ


def test_terminal_distinction():
    a, b = point("a"), point("b")
    modules = path(a, b)
    states = {
        k: KPState(
            kp_id=k,
            learning_stage="mastered",
            qualitative_verified=True,
            mastery_score=0.85,
            independent_attempts=2,
        )
        for k in "ab"
    }
    for deferred, completed in [(False, True), (True, False), (False, False)]:
        if not completed:
            states["b"] = KPState(kp_id="b", deferred=deferred)
        result = compute_policy_constraints(a, states["a"], modules, states, "idle")
        assert (result.course_completed, result.all_remaining_deferred) == (
            completed,
            deferred,
        )
        assert compute_course_progress(modules, states) == (
            100 if completed else 50,
            completed,
            deferred,
        )
        assert select_next_kp(modules, states) == (
            None if completed or deferred else "b"
        )
        if not deferred:
            assert result.recommended_action == Action.ADVANCE_NEXT


@pytest.mark.parametrize("kind", list(KnowledgeType))
def test_idle_matrix(kind):
    kp = point("a", kind)
    modules = path(kp, point("b"))
    for stage, explains, failures, used, probe, verified, score, deferred in product(
        LearningStage,
        [0, 2],
        [0, 2],
        [False, True],
        [0, 1],
        [False, True],
        [0, 0.85],
        [False, True],
    ):
        state = KPState(
            kp_id="a",
            learning_stage=stage,
            consecutive_explains=explains,
            consecutive_failures=failures,
            rescue_explain_used=used,
            probe_count=probe,
            qualitative_verified=verified,
            mastery_score=score,
            independent_attempts=2,
            independent_application_successes=1,
            deferred=deferred,
        )
        for other in [False, True]:
            states = {"a": state, "b": KPState(kp_id="b", deferred=other)}
            result = compute_policy_constraints(kp, state, modules, states, "idle")
            assert (
                result.allowed_actions
                and result.recommended_action in result.allowed_actions
            )
            if not is_kp_mastered(kp, state):
                assert Action.ADVANCE_NEXT not in result.allowed_actions
