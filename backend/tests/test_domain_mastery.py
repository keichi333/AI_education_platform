import pytest

from app.domain.mastery import (
    apply_evaluation_update,
    apply_exposure_update,
    compute_quantitative_mastery,
    is_kp_mastered,
)
from app.domain.models import AttemptRecord, KnowledgePoint, KPState, MisconceptionItem


def point(kind="concept"):
    return KnowledgePoint(
        id="k",
        name="n",
        summary="s",
        type=kind,
        mastery_criteria="c",
        source_chunk_ids=["x"],
        prerequisite_ids=[],
    )


def attempt(key, verdict="correct", kind="recall", **overrides):
    data = {
        "assessment_id": str(key),
        "assessment_kind": kind,
        "is_independent": True,
        "verdict": verdict,
        "is_scoring_evidence": True,
    }
    return AttemptRecord(**(data | overrides))


def test_unique_window_and_caps():
    a, b = attempt(1), attempt(2)
    assert compute_quantitative_mastery([]) == (0, "low")
    assert compute_quantitative_mastery([a, a]) == (0.55, "low")
    assert compute_quantitative_mastery([a, b]) == (0.85, "medium")
    assert compute_quantitative_mastery([a, attempt(2, "incorrect")])[
        0
    ] == pytest.approx(0.95 / 1.95)
    history = [
        a,
        b,
        attempt(3, "partial"),
        attempt(4, "incorrect"),
        attempt(5),
        attempt(6),
    ]
    history.extend(
        [
            attempt(7, voided=True),
            attempt(8, is_independent=False),
            attempt(9, "ungraded"),
            attempt(10, evidence_type="quiz_attempt"),
            attempt(11, is_scoring_evidence=False),
            attempt(12, kind="diagnostic"),
            attempt(13, kind="socratic"),
            attempt(14, kind="feynman"),
            b,
        ]
    )
    score, confidence = compute_quantitative_mastery(history)
    assert score == pytest.approx((0.50 + 0.70 * 0.5 + 0.95 + 1) / 4)
    assert confidence == "high"


@pytest.mark.parametrize(
    "kind,score,n,q,applied,passed",
    [
        ("memory", 0.85, 1, False, 0, False),
        ("memory", 0.85, 2, False, 0, True),
        ("procedure", 0.849, 2, False, 0, False),
        ("procedure", 0.85, 2, False, 0, True),
        ("concept", 1, 3, False, 1, False),
        ("concept", 0.79, 2, True, 0, False),
        ("concept", 0.80, 2, True, 0, True),
        ("concept", 0.55, 1, True, 1, True),
        ("design", 0.79, 2, True, 1, False),
        ("design", 0.80, 2, True, 0, False),
        ("design", 0.80, 2, False, 1, False),
        ("design", 0.80, 2, True, 1, True),
    ],
)
def test_gates(kind, score, n, q, applied, passed):
    state = KPState(
        kp_id="k",
        mastery_score=score,
        independent_attempts=n,
        qualitative_verified=q,
        independent_application_successes=applied,
    )
    assert is_kp_mastered(point(kind), state) is passed


def test_independence_and_pure_updates():
    start = KPState(kp_id="k")
    covered = apply_exposure_update(start)
    assert start == KPState(kp_id="k")
    assert covered.learning_stage == "covered" and covered.mastery_score == 0
    assert covered.turns_spent == covered.consecutive_explains == 1
    assisted = apply_evaluation_update(
        point(), covered, [], "application", "correct", False
    )
    assert (
        assisted.learning_stage == "practiced_assisted"
        and assisted.assisted_attempts == 1
    )
    assert assisted.mastery_score == assisted.independent_application_successes == 0
    assert not apply_evaluation_update(
        point(), assisted, [], "feynman", "correct", False
    ).qualitative_verified
    verified = apply_evaluation_update(
        point(), assisted, [], "feynman", "correct", True
    )
    assert verified.qualitative_verified and verified.independent_attempts == 0
    a = attempt("a", kind="application")
    passed = apply_evaluation_update(
        point(), verified, [a, a], "application", "correct", True
    )
    assert (
        passed.independent_application_successes
        == passed.independent_attempts
        == passed.independent_successes
        == 1
    )
    assert passed.mastery_score == 0.55 and passed.learning_stage == "mastered"
    assert apply_exposure_update(passed).learning_stage == "mastered"
    assert "probe_count" not in passed.to_public("mastered").model_dump()


@pytest.mark.parametrize("kind", ["diagnostic", "socratic"])
def test_diagnostic_signals(kind):
    state = KPState(kp_id="k", consecutive_failures=2, rescue_explain_used=True)
    item = MisconceptionItem(id="m", tag="x", description="d", detected_at="t")
    assert (
        apply_evaluation_update(point(), state, [], kind, "ungraded", True, item)
        == state
    )
    wrong = apply_evaluation_update(point(), state, [], kind, "incorrect", True, item)
    assert wrong.consecutive_failures == 3 and wrong.active_misconceptions == [item]
    assert not state.active_misconceptions
    fixed = apply_evaluation_update(
        point(),
        wrong,
        [],
        kind,
        "correct",
        True,
        item.model_copy(update={"resolved": True}),
    )
    assert not fixed.active_misconceptions and not fixed.rescue_explain_used
    assert (
        fixed.mastery_score
        == fixed.independent_attempts
        == fixed.consecutive_failures
        == 0
    )


def test_transfer_counts_as_application():
    records = [attempt(1), attempt(2, kind="transfer")]
    state = apply_evaluation_update(
        point("design"), KPState(kp_id="k"), records, "transfer", "correct", True
    )
    assert state.independent_application_successes == 1 and state.mastery_score == 0.85
    assert (
        state.learning_stage == "practiced_independent"
        and not state.qualitative_verified
    )
    with pytest.raises(ValueError):
        apply_evaluation_update(point(), state, [], "application", "correct", True)
