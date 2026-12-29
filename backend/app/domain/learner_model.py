"""Online estimates, separate from the mastery evidence ledger."""

import json
import math
from collections import Counter
from datetime import datetime

from .dag import Modules
from .mastery import is_kp_mastered
from .models import (
    CognitiveState,
    DifficultyLevel,
    ErrorType,
    EvidenceType,
    KnowledgePoint,
    KnowledgeType,
    KPState,
    LearnerDiagnosticsPublic,
    LearnerLevel,
    LearnerProfile,
    LearningStage,
    LevelTransition,
    MicroPlan,
    ScaffoldingLevel,
    Verdict,
)
from .models import TeachingAction as A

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


def _pass_probability(theta: float, difficulty: DifficultyLevel) -> float:
    return 1 / (1 + math.exp(_DIFFICULTY[difficulty] - theta))


def select_zpd_difficulty(
    profile: LearnerProfile, state: KPState, *, scaffold_dependency: float = 0.0
) -> tuple[DifficultyLevel, ScaffoldingLevel]:
    if state.consecutive_failures >= 2:
        return DifficultyLevel.EASY, ScaffoldingLevel.HIGH
    target = min(
        _DIFFICULTY,
        key=lambda level: abs(_pass_probability(profile.ability_theta, level) - 0.75),
    )
    strong = state.cognitive.get("p_mastery", 0) >= 0.82 or state.mastery_score >= 0.80
    if strong and not state.consecutive_failures:
        target = DifficultyLevel.HARD
    level = profile.effective_level
    if scaffold_dependency >= 0.45 or state.consecutive_failures:
        support = ScaffoldingLevel.MEDIUM
    elif target == DifficultyLevel.HARD and (strong or level == LearnerLevel.ADVANCED):
        support = ScaffoldingLevel.LOW
    elif target == DifficultyLevel.EASY and level == LearnerLevel.BEGINNER:
        support = ScaffoldingLevel.HIGH
    else:
        support = ScaffoldingLevel.MEDIUM
    return target, support


def build_micro_plan(
    kp: KnowledgePoint, state: KPState, profile: LearnerProfile, now: datetime
) -> MicroPlan:
    """A rolling suggestion. Only the current turn's policy can authorize an action."""
    qualitative = kp.type in (KnowledgeType.CONCEPT, KnowledgeType.DESIGN)
    needs_retell = qualitative and not state.qualitative_verified
    if state.learning_stage == LearningStage.MASTERED:
        steps = [A.ADVANCE_NEXT, A.DIAGNOSE_PROBE]
        reason = "已达标，推进后先了解下一知识点的基础。"
    elif state.consecutive_failures >= 2:
        steps = [A.POP_QUIZ, A.FEYNMAN_RETELL if needs_retell else A.ADVANCE_NEXT]
        if not state.rescue_explain_used:
            steps.insert(0, A.EXPLAIN_CONCEPT)
        reason = "降低难度，分步检验薄弱环节，达标后再推进。"
    else:
        steps = []
        if state.learning_stage == LearningStage.NOT_STARTED and not state.probe_count:
            steps.append(
                A.DIAGNOSE_PROBE
                if profile.effective_level == LearnerLevel.ADVANCED
                else A.EXPLAIN_CONCEPT
            )
        if needs_retell:
            steps.append(A.FEYNMAN_RETELL)
        # Would a successful retell alone meet the existing mastery rules?
        if not needs_retell or not is_kp_mastered(
            kp, state.model_copy(update={"qualitative_verified": True})
        ):
            steps.append(A.POP_QUIZ)
        if len(steps) < 3:
            steps.append(A.ADVANCE_NEXT)
        reason = (
            "先确认能否独立复述，再按缺失证据安排应用检验。"
            if needs_retell
            else "用独立练习确认熟练度，达标后再推进。"
        )
    return MicroPlan(
        kp_id=kp.id, steps=steps, rationale=reason, updated_at=now.isoformat()
    )


def learner_model_summary(
    profile: LearnerProfile,
    state: KPState,
    diagnostics: LearnerDiagnosticsPublic | None = None,
) -> dict:
    plan = profile.micro_plan
    return {
        "declared_level": profile.learner_level,
        "effective_level": profile.effective_level,
        "ability_theta": profile.ability_theta,
        "bkt_p_mastery": state.cognitive.get("p_mastery"),
        "scaffold_dependency": diagnostics.scaffold_dependency if diagnostics else 0.0,
        "dominant_error_type": diagnostics.dominant_error_type if diagnostics else None,
        "metacognitive_calibration": diagnostics.metacognitive_calibration
        if diagnostics
        else None,
        "micro_plan": plan.model_dump(mode="json")
        if plan and plan.kp_id == state.kp_id
        else None,
    }


def _bounded_prior(value: float) -> float:
    return min(0.70, max(0.08, value))


def compute_dag_prior(
    kp: KnowledgePoint, kp_states: dict[str, KPState], declared_level: LearnerLevel
) -> float:
    base = _PRIOR[declared_level]
    signals = []
    for key in kp.prerequisite_ids:
        parent = kp_states.get(key)
        if parent is None:
            continue
        belief = parent.cognitive
        if (
            belief.get("observation_count", 0) > 0
            and belief.get("p_mastery") is not None
        ):
            signals.append(float(belief["p_mastery"]))
        elif parent.pre_mastered:
            signals.append(0.75)
        elif (
            parent.learning_stage == LearningStage.MASTERED and parent.mastery_score > 0
        ):
            signals.append(parent.mastery_score)
    if not signals:
        return base
    return _bounded_prior(base + 0.30 * (sum(signals) / len(signals) - base))


def propagate_dag_priors(
    modules: Modules,
    kp_states: dict[str, KPState],
    declared_level: LearnerLevel,
    now: datetime,
) -> dict[str, KPState]:
    # A prior alone is never evidence for the next edge, regardless of module order.
    changes = {}
    for module in modules:
        for kp in module.knowledge_points:
            state = kp_states.get(kp.id)
            if (
                not kp.prerequisite_ids
                or state is None
                or state.pre_mastered
                or state.learning_stage == LearningStage.MASTERED
                or state.cognitive.get("observation_count", 0) != 0
            ):
                continue
            prior = compute_dag_prior(kp, kp_states, declared_level)
            current = state.cognitive.get("p_mastery")
            if current is None:
                if prior == _PRIOR[declared_level]:
                    continue
            elif abs(current - prior) < 0.005:
                continue
            cognitive = initial_cognitive_state(
                kp.type, declared_level, now, prior_override=prior
            )
            changes[kp.id] = state.model_copy(
                update={"cognitive": cognitive.model_dump()}
            )
    return changes


def initial_cognitive_state(
    kp_type: KnowledgeType,
    declared_level: LearnerLevel,
    now: datetime,
    *,
    prior_override: float | None = None,
) -> CognitiveState:
    transit, slip, guess = _PARAMS[kp_type]
    return CognitiveState(
        p_mastery=_PRIOR[declared_level]
        if prior_override is None
        else _bounded_prior(prior_override),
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
    prior_override: float | None = None,
) -> CognitiveState:
    state = state or initial_cognitive_state(
        kp_type, declared_level, now, prior_override=prior_override
    )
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
        expected = _pass_probability(theta, difficulty)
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
