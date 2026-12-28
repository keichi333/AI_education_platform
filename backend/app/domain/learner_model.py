"""Online estimates, separate from the mastery evidence ledger."""

import json
import math
from collections import Counter
from datetime import datetime

from .models import (
    CognitiveState,
    DifficultyLevel,
    ErrorType,
    EvidenceType,
    KnowledgeType,
    KPState,
    LearnerDiagnosticsPublic,
    LearnerLevel,
    LearnerProfile,
    LevelTransition,
    Verdict,
)

_PARAMS = {
    KnowledgeType.MEMORY: (0.22, 0.10, 0.22),
    KnowledgeType.CONCEPT: (0.20, 0.10, 0.18),
    KnowledgeType.PROCEDURE: (0.18, 0.12, 0.15),
    KnowledgeType.DESIGN: (0.15, 0.12, 0.12),
}
_PRIOR = {
    LearnerLevel.BEGINNER: 0.15,
    LearnerLevel.INTERMEDIATE: 0.30,
    LearnerLevel.ADVANCED: 0.45,
}
_THETA = {
    LearnerLevel.BEGINNER: -0.6,
    LearnerLevel.INTERMEDIATE: 0.0,
    LearnerLevel.ADVANCED: 0.6,
}
_DIFFICULTY = {
    DifficultyLevel.EASY: -0.6,
    DifficultyLevel.MEDIUM: 0.0,
    DifficultyLevel.HARD: 0.6,
}
_SCORE = {Verdict.CORRECT: 1.0, Verdict.PARTIAL: 0.5, Verdict.INCORRECT: 0.0}


def initial_cognitive_state(
    kp_type: KnowledgeType, declared_level: LearnerLevel, now: datetime
) -> CognitiveState:
    transit, slip, guess = _PARAMS[kp_type]
    return CognitiveState(
        p_mastery=_PRIOR[declared_level],
        p_transit=transit,
        p_slip=slip,
        p_guess=guess,
        updated_at=now.isoformat(),
    )


def update_bkt(
    state: CognitiveState | None,
    kp_type: KnowledgeType,
    declared_level: LearnerLevel,
    verdict: Verdict,
    *,
    is_independent: bool,
    now: datetime,
) -> CognitiveState:
    state = state or initial_cognitive_state(kp_type, declared_level, now)
    if verdict == Verdict.UNGRADED:
        return state
    prior, slip, guess = state.p_mastery, state.p_slip, state.p_guess
    if is_independent:
        correct = prior * (1 - slip) / (prior * (1 - slip) + (1 - prior) * guess)
        wrong = prior * slip / (prior * slip + (1 - prior) * (1 - guess))
        score = _SCORE[verdict]
        posterior = score * correct + (1 - score) * wrong
        prob = min(0.99, max(0.01, posterior + (1 - posterior) * state.p_transit))
    elif verdict == Verdict.CORRECT:
        prob = min(0.45, prior + 0.03)
    else:
        return state
    return state.model_copy(
        update={
            "p_mastery": prob,
            "observation_count": state.observation_count + 1,
            "updated_at": now.isoformat(),
        }
    )


def initial_theta(level: LearnerLevel) -> float:
    return _THETA[level]


def _next_level(level: LearnerLevel, theta: float) -> LearnerLevel:
    if level == LearnerLevel.BEGINNER and theta >= 0.25:
        return LearnerLevel.INTERMEDIATE
    if level == LearnerLevel.ADVANCED and theta <= 0.35:
        return LearnerLevel.INTERMEDIATE
    if level == LearnerLevel.INTERMEDIATE:
        if theta >= 0.85:
            return LearnerLevel.ADVANCED
        if theta <= -0.25:
            return LearnerLevel.BEGINNER
    return level


def update_ability_and_level(
    profile: LearnerProfile,
    verdict: Verdict,
    *,
    is_independent: bool,
    difficulty: DifficultyLevel = DifficultyLevel.MEDIUM,
    now: datetime,
) -> tuple[LearnerProfile, LevelTransition | None]:
    if verdict == Verdict.UNGRADED:
        return profile, None
    result = profile.model_copy()
    theta = profile.ability_theta
    if is_independent:
        expected = 1 / (1 + math.exp(_DIFFICULTY[difficulty] - theta))
        theta += 0.35 * (_SCORE[verdict] - expected)
        result.independent_eval_count += 1
    elif verdict == Verdict.INCORRECT:
        theta -= 0.15
    else:
        return profile, None
    result.ability_theta = min(2.0, max(-2.0, theta))
    if result.independent_eval_count < 2:
        result.effective_level = profile.learner_level
        return result, None
    result.effective_level = _next_level(profile.effective_level, result.ability_theta)
    if result.effective_level == profile.effective_level:
        return result, None
    transition = LevelTransition(
        from_level=profile.effective_level,
        to_level=result.effective_level,
        theta=result.ability_theta,
        changed_at=now.isoformat(),
        reason="能力估计达到升级阈值"
        if theta > profile.ability_theta
        else "能力估计达到降级阈值",
    )
    result.level_transitions = [*profile.level_transitions[-9:], transition]
    return result, transition


def build_learner_diagnostics(
    profile: LearnerProfile, kp_states: dict[str, KPState], evidence_rows: list[dict]
) -> LearnerDiagnosticsPublic:
    """Rows are chronological. Each claim can match only the next graded assessment."""
    assisted = sum(s.assisted_attempts for s in kp_states.values())
    independent = sum(s.independent_attempts for s in kp_states.values())
    errors = Counter()
    visual = pairs = passed = 0
    pending = set()
    for row in evidence_rows:
        if row.get("voided"):
            continue
        payload = row.get("payload", row.get("payload_json", row))
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except json.JSONDecodeError:
                continue
        if not isinstance(payload, dict):
            continue
        kind = row.get("evidence_type")
        key = (row.get("thread_id", "main"), row.get("kp_id"))
        event = payload.get("event")
        if kind == EvidenceType.BEHAVIOR_SIGNAL:
            if event not in ("hint_used", "retell_peeked") and (
                payload.get("block_id")
                or str(event or "").startswith(
                    ("widget", "diagram", "svg", "step_svg", "visual")
                )
            ):
                visual += 1
        elif kind == EvidenceType.DIALOGUE_SIGNAL and (
            event == "claim_understood" or payload.get("claim_understood")
        ):
            pending.add(key)
        elif (
            kind == EvidenceType.EVALUATION_RECORD and payload.get("verdict") in _SCORE
        ):
            error = payload.get("error_type")
            if (
                isinstance(error, str)
                and error in ErrorType
                and payload["verdict"] != Verdict.CORRECT
            ):
                errors[error] += 1
            if key in pending:
                pending.remove(key)
                pairs += 1
                passed += payload["verdict"] == Verdict.CORRECT
    return LearnerDiagnosticsPublic(
        declared_level=profile.learner_level,
        effective_level=profile.effective_level,
        ability_theta=profile.ability_theta,
        scaffold_dependency=assisted / max(1, independent + assisted),
        error_distribution=dict(errors),
        dominant_error_type=errors.most_common(1)[0][0] if errors else None,
        visual_engagement_count=visual,
        metacognitive_calibration=passed / pairs if pairs else None,
        level_transitions=profile.level_transitions,
    )
