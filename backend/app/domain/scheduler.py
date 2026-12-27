"""Deterministic retention scheduling. The caller supplies the clock and evidence."""

import math
from datetime import UTC, datetime, timedelta

from .dag import Modules, States
from .models import (
    KnowledgeType,
    KPState,
    LearningStage,
    RetentionPublic,
    RetentionState,
    ReviewTaskPublic,
    Verdict,
)

DEFAULT_DESIRED_RETENTION = 0.90
SAME_SESSION_DAYS = 0.25
INTERVAL_SEQUENCES = {
    KnowledgeType.MEMORY: (0, 1, 3, 7, 14, 30, 60),
    KnowledgeType.CONCEPT: (3, 7, 14, 30),
    KnowledgeType.PROCEDURE: (3, 7, 14),
    KnowledgeType.DESIGN: (14, 28),
}
_PRIORITY = {kind: rank for rank, kind in enumerate(INTERVAL_SEQUENCES, 2)}
_DIFFICULTY = {
    KnowledgeType.MEMORY: 0.3,
    KnowledgeType.CONCEPT: 0.4,
    KnowledgeType.PROCEDURE: 0.5,
    KnowledgeType.DESIGN: 0.6,
}
_DAY = timedelta(days=1)


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _parse(value: str) -> datetime:
    return _utc(datetime.fromisoformat(value))


def validate_desired_retention(target: float) -> None:
    if not 0.70 <= target <= 0.99:
        raise ValueError("目标保持率须在 0.70 至 0.99 之间")


def _prior(days: float) -> float:
    # Calibrate priors at 90%. A user's target changes deadlines, never stability.
    return max(0.5, days / -math.log(DEFAULT_DESIRED_RETENTION))


def _deadline(state: RetentionState, kp_type: KnowledgeType, anchor: datetime) -> str:
    days = -math.log(state.desired_retention) * state.stability_days
    if not state.review_count and INTERVAL_SEQUENCES[kp_type][0] == 0:
        days = 0
    elif state.scheduled_after_failure:
        days *= 0.5
    return (anchor + timedelta(days=days)).isoformat()


def initial_retention(
    kp_type: KnowledgeType,
    now: datetime,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
) -> RetentionState:
    now = _utc(now)
    state = RetentionState(
        stability_days=_prior(INTERVAL_SEQUENCES[kp_type][0]),
        difficulty=_DIFFICULTY[kp_type],
        retrievability=1.0,
        desired_retention=desired_retention,
        last_scheduled_at=now.isoformat(),
    )
    state.next_review_at = _deadline(state, kp_type, now)
    return state


def retrievability(state: RetentionState, now: datetime) -> float:
    anchor = state.last_review_at or state.last_scheduled_at
    elapsed = max(0.0, (_utc(now) - _parse(anchor)) / _DAY) if anchor else 0.0
    return math.exp(-elapsed / state.stability_days)


def schedule_review(
    state: RetentionState | None,
    kp_type: KnowledgeType,
    verdict: Verdict,
    *,
    now: datetime,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
) -> RetentionState | None:
    verdict = Verdict(verdict)
    if verdict == Verdict.UNGRADED:
        return state
    validate_desired_retention(desired_retention)
    now = _utc(now)
    previous = state or initial_retention(kp_type, now, desired_retention)
    result = previous.model_copy()
    last = _parse(previous.last_review_at) if previous.last_review_at else None
    if last:
        now = max(last, now)
    elapsed = (now - last) / _DAY if last else 0.0
    result.review_count += 1
    result.last_review_at = now.isoformat()
    result.retrievability = 1.0
    if last and elapsed < SAME_SESSION_DAYS and verdict == Verdict.CORRECT:
        # Keep the durable schedule anchor, difficulty, round and deadline intact.
        return result

    intervals = INTERVAL_SEQUENCES[kp_type]
    recall = retrievability(previous, now)
    result.last_scheduled_at = now.isoformat()
    result.scheduled_after_failure = verdict != Verdict.CORRECT
    if verdict == Verdict.CORRECT:
        result.consecutive_correct += 1
        result.consecutive_wrong = 0
        result.difficulty = max(0.05, previous.difficulty - 0.03)
        if last:
            result.interval_index = min(previous.interval_index + 1, len(intervals) - 1)
            # Use the next prior as a soft target, not a floor after a lapse.
            effort = 1 - recall
            spacing = min(elapsed / previous.stability_days, 4.0)
            gain = (1 - result.difficulty) * (0.8 + effort + 0.15 * spacing)
            adaptive = previous.stability_days * (1 + gain)
            prior = _prior(intervals[result.interval_index])
            result.stability_days = min(
                36500, adaptive + 0.25 * max(0, min(prior, adaptive * 2) - adaptive)
            )
        elif intervals[0] == 0:
            # The initial zero-day memory check has just been completed.
            result.interval_index = 1
            result.stability_days = _prior(intervals[1])
    else:
        partial = verdict == Verdict.PARTIAL
        result.lapse_count += 1
        result.consecutive_correct = 0
        result.consecutive_wrong += 1
        result.interval_index = max(0, previous.interval_index - 1)
        result.difficulty = min(0.95, previous.difficulty + (0.05 if partial else 0.1))
        factor = (0.8 if partial else 0.55) - 0.2 * recall
        result.stability_days = max(0.05, previous.stability_days * factor)
    result.next_review_at = _deadline(result, kp_type, now)
    return result


def _overdue_seconds(due_at: str, now: datetime) -> float:
    return max(0.0, (_utc(now) - _parse(due_at)).total_seconds())


def forgetting_risk(state: RetentionState, kp_state: KPState, now: datetime) -> float:
    risk = 1 - retrievability(state, now)
    if state.next_review_at:
        overdue = _overdue_seconds(state.next_review_at, now) / _DAY.total_seconds()
        risk += min(0.25, overdue / 7)
    if any(not m.resolved for m in kp_state.active_misconceptions):
        risk += 0.2
    return min(1.0, risk + min(0.2, 0.1 * state.lapse_count))


def project_retention_public(
    retention_dict: dict, kp_state: KPState, now: datetime
) -> RetentionPublic | None:
    if "stability_days" not in retention_dict:
        return None
    state = RetentionState.model_validate(retention_dict)
    return RetentionPublic(
        stability_days=state.stability_days,
        difficulty=state.difficulty,
        desired_retention=state.desired_retention,
        next_review_at=state.next_review_at,
        last_review_at=state.last_review_at,
        review_count=state.review_count,
        lapse_count=state.lapse_count,
        retrievability=round(retrievability(state, now), 6),
        forgetting_risk=round(forgetting_risk(state, kp_state, now), 6),
        is_due=state.next_review_at is not None
        and _parse(state.next_review_at) <= _utc(now),
    )


def rescale_desired_retention(
    state: RetentionState,
    kp_type: KnowledgeType,
    desired_retention: float,
    now: datetime,
) -> RetentionState:
    validate_desired_retention(desired_retention)
    result = state.model_copy(update={"desired_retention": desired_retention})
    anchor = state.last_scheduled_at or state.last_review_at
    if anchor:
        result.next_review_at = _deadline(result, kp_type, _parse(anchor))
    elif state.next_review_at and _parse(state.next_review_at) > _utc(now):
        remaining = _parse(state.next_review_at) - _utc(now)
        ratio = math.log(desired_retention) / math.log(state.desired_retention)
        result.next_review_at = (_utc(now) + remaining * ratio).isoformat()
    return result


def build_review_queue(
    modules: Modules, kp_states: States, now: datetime
) -> list[ReviewTaskPublic]:
    items = []
    now = _utc(now)
    for module in modules:
        for kp in module.knowledge_points:
            state = kp_states[kp.id]
            if state.learning_stage == LearningStage.NOT_STARTED:
                continue
            review = project_retention_public(state.retention, state, now)
            if not review or not review.next_review_at:
                continue
            days = (now - _parse(review.next_review_at)) / _DAY
            if days >= 1:
                timing = f"已到期 {int(days)} 天"
            elif days >= 0:
                timing = "今天已到期"
            else:
                timing = f"还有 {math.ceil(-days)} 天到期"
            reason = f"{timing}，当前记忆保持率 {review.retrievability:.0%}"
            if any(not m.resolved for m in state.active_misconceptions):
                reason += "，仍有待纠正的误解"
            items.append(
                ReviewTaskPublic(
                    kp_id=kp.id,
                    kp_name=kp.name,
                    kp_type=kp.type,
                    module_name=module.name,
                    learning_stage=state.learning_stage,
                    mastery_score=state.mastery_score,
                    due_at=review.next_review_at,
                    is_due=review.is_due,
                    forgetting_risk=review.forgetting_risk,
                    retrievability=review.retrievability,
                    priority=_PRIORITY[kp.type],
                    reason=reason,
                )
            )
    return sorted(
        items,
        key=lambda t: (
            -t.forgetting_risk,
            -_overdue_seconds(t.due_at, now),
            t.priority,
            t.kp_id,
        ),
    )
