"""Pure projections of chronological assessment evidence onto a single KP."""

from .models import AssessmentKind as Kind
from .models import (
    AttemptRecord,
    ConfidenceLevel,
    EvidenceType,
    KnowledgePoint,
    KnowledgeType,
    KPState,
    MisconceptionItem,
    Verdict,
)
from .models import LearningStage as Stage

_QUANTITATIVE = {Kind.RECALL, Kind.APPLICATION, Kind.TRANSFER}
_POINTS = {Verdict.CORRECT: 1, Verdict.PARTIAL: 0.5, Verdict.INCORRECT: 0}
_WEIGHTS = (0.50, 0.70, 0.85, 0.95, 1.00)
# V1.1 deliberately raises DeepTutor's one/two-attempt caps from 0.50/0.80.
_CAPS = {1: 0.55, 2: 0.85}


def _eligible(attempts: list[AttemptRecord]) -> list[AttemptRecord]:
    unique = {}
    for a in attempts:
        if (
            a.evidence_type == EvidenceType.EVALUATION_RECORD
            and a.is_scoring_evidence
            and a.is_independent
            and not a.voided
            and a.verdict != Verdict.UNGRADED
            and a.assessment_kind in _QUANTITATIVE
        ):
            unique.setdefault(a.assessment_id, a)
    return list(unique.values())


def _weighted(attempts: list[AttemptRecord]) -> tuple[float, ConfidenceLevel]:
    recent = attempts[-5:]
    n = len(recent)
    if not n:
        return 0.0, ConfidenceLevel.LOW
    weights = _WEIGHTS[-n:]
    avg = sum(
        w * _POINTS[a.verdict] for w, a in zip(weights, recent, strict=True)
    ) / sum(weights)
    confidence = {1: ConfidenceLevel.LOW, 2: ConfidenceLevel.MEDIUM}.get(
        n, ConfidenceLevel.HIGH
    )
    return min(avg, _CAPS.get(n, 1.0)), confidence


def compute_quantitative_mastery(
    scoring_attempts: list[AttemptRecord],
) -> tuple[float, ConfidenceLevel]:
    """Input order is oldest to newest. Filter and deduplicate before windowing."""
    return _weighted(_eligible(scoring_attempts))


def is_kp_mastered(kp: KnowledgePoint, state: KPState) -> bool:
    if kp.id != state.kp_id:
        raise ValueError("State does not belong to knowledge point")
    # A recorded outline declaration bypasses prerequisites without inventing attempts.
    if state.pre_mastered and not state.independent_attempts:
        return True
    if kp.type in (KnowledgeType.MEMORY, KnowledgeType.PROCEDURE):
        return state.mastery_score >= 0.85 and state.independent_attempts >= 2
    if not state.qualitative_verified:
        return False
    quantitative = state.mastery_score >= 0.80
    applied = state.independent_application_successes >= 1
    if kp.type == KnowledgeType.CONCEPT:
        return quantitative or applied
    return quantitative and applied


def apply_exposure_update(state: KPState, *, is_rescue: bool = False) -> KPState:
    result = state.model_copy(deep=True)
    if result.learning_stage == Stage.NOT_STARTED:
        result.learning_stage = Stage.COVERED
    result.consecutive_explains += 1
    result.turns_spent += 1
    result.state_version += 1
    if is_rescue or state.consecutive_failures >= 2:
        result.rescue_explain_used = True
    return result


def apply_probe_update(state: KPState) -> KPState:
    result = state.model_copy(deep=True)
    result.probe_count += 1
    result.turns_spent += 1
    result.consecutive_explains = 0
    result.state_version += 1
    return result


def apply_evaluation_update(
    kp: KnowledgePoint,
    state: KPState,
    scoring_attempts: list[AttemptRecord],
    assessment_kind: Kind,
    verdict: Verdict,
    is_independent: bool,
    misconception_item: MisconceptionItem | None = None,
    *,
    retention_only: bool = False,
) -> KPState:
    """Apply one newly claimed evaluation. Supply full ascending history including this score.

    The caller claims non-scoring interactions once. Quantitative totals are rebuilt
    from unique evidence, never incremented from a possibly duplicated submission.
    """
    if verdict == Verdict.UNGRADED:
        return state
    if kp.id != state.kp_id:
        raise ValueError("State does not belong to knowledge point")
    result = state.model_copy(deep=True)
    result.state_version += 1
    result.consecutive_explains = 0
    if verdict == Verdict.CORRECT:
        result.consecutive_failures = 0
        result.rescue_explain_used = False
    elif verdict == Verdict.INCORRECT:
        result.consecutive_failures += 1

    if misconception_item:
        result.active_misconceptions = [
            item
            for item in result.active_misconceptions
            if item.id != misconception_item.id
        ]
        if not misconception_item.resolved:
            result.active_misconceptions.append(
                misconception_item.model_copy(deep=True)
            )

    if retention_only or assessment_kind in (Kind.DIAGNOSTIC, Kind.SOCRATIC):
        return result
    if not is_independent:
        result.assisted_attempts += 1
        if result.learning_stage in (Stage.NOT_STARTED, Stage.COVERED):
            result.learning_stage = Stage.PRACTICED_ASSISTED
        return result

    if assessment_kind == Kind.FEYNMAN:
        if verdict == Verdict.CORRECT:
            result.qualitative_verified = True
    else:
        records = _eligible(scoring_attempts)
        if not records or (records[-1].assessment_kind, records[-1].verdict) != (
            assessment_kind,
            verdict,
        ):
            raise ValueError(
                "Expected current independent evaluation in scoring_attempts"
            )
        result.mastery_score, result.confidence = _weighted(records)
        result.independent_attempts = len(records)
        successes = [a for a in records if a.verdict == Verdict.CORRECT]
        result.independent_successes = len(successes)
        result.independent_application_successes = sum(
            a.assessment_kind in (Kind.APPLICATION, Kind.TRANSFER) for a in successes
        )
    result.learning_stage = (
        Stage.MASTERED if is_kp_mastered(kp, result) else Stage.PRACTICED_INDEPENDENT
    )
    return result
