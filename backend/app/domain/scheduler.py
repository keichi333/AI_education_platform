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
    ReviewStrategyId,
    ReviewStrategyPreset,
    ReviewTaskPublic,
    Verdict,
)

DEFAULT_DESIRED_RETENTION = 0.90
SAME_SESSION_DAYS = 0.25

# FSRS-6 defaults from open-spaced-repetition/fsrs-rs.
_W6 = (
    0.212,
    1.2931,
    2.3065,
    8.2956,
    6.4133,
    0.8334,
    3.0194,
    0.001,
    1.8722,
    0.1666,
    0.796,
    1.4835,
    0.0614,
    0.2629,
    1.6483,
    0.6014,
    1.8729,
    0.5425,
    0.0912,
    0.0658,
    0.1542,
)
_RATING = {Verdict.INCORRECT: 1, Verdict.PARTIAL: 2, Verdict.CORRECT: 3}
_COLD_DAYS = {
    KnowledgeType.MEMORY: 0,
    KnowledgeType.CONCEPT: 3,
    KnowledgeType.PROCEDURE: 3,
    KnowledgeType.DESIGN: 14,
}
_PRIORITY = {kind: rank for rank, kind in enumerate(_COLD_DAYS, 2)}
REVIEW_STRATEGY_PRESETS = {
    key: ReviewStrategyPreset(
        id=key, name=name, description=description, desired_retention=target
    )
    for key, name, description, target in (
        (ReviewStrategyId.DAILY_LONG_TERM, "日常长期", "按标准间隔安排长期复习", 0.90),
        (ReviewStrategyId.EXAM_SPRINT, "考前冲刺", "缩短全部知识点的复习间隔", 0.95),
        (
            ReviewStrategyId.SCIENCE_REASONING,
            "理科推理",
            "延长概念和程序类知识点的复习间隔",
            0.88,
        ),
        (
            ReviewStrategyId.MEMORY_INTENSIVE,
            "记忆强化",
            "缩短记忆类知识点的复习间隔",
            0.92,
        ),
    )
}


def get_review_strategy(strategy_id: ReviewStrategyId) -> ReviewStrategyPreset:
    return REVIEW_STRATEGY_PRESETS[ReviewStrategyId(strategy_id)]


def _multiplier(strategy: ReviewStrategyId, kind: KnowledgeType) -> float:
    if strategy == ReviewStrategyId.EXAM_SPRINT:
        return 0.65
    if strategy == ReviewStrategyId.SCIENCE_REASONING and kind in (
        KnowledgeType.CONCEPT,
        KnowledgeType.PROCEDURE,
    ):
        return 1.15
    if strategy == ReviewStrategyId.MEMORY_INTENSIVE and kind == KnowledgeType.MEMORY:
        return 0.80
    return 1.0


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


def _curve_params(state: RetentionState | None) -> tuple[float, float]:
    if state is not None and state.algorithm != "fsrs6":
        return -0.5, 19 / 81
    decay = -(state.fsrs_decay if state and state.fsrs_decay is not None else _W6[20])
    return decay, 0.9 ** (1 / decay) - 1


_DEFAULT_DECAY, _DEFAULT_FACTOR = _curve_params(None)


def _interval(
    stability: float,
    target: float,
    strategy: ReviewStrategyId,
    kind: KnowledgeType,
    decay: float = _DEFAULT_DECAY,
    factor: float = _DEFAULT_FACTOR,
) -> float:
    return (
        stability * ((target ** (1 / decay) - 1) / factor) * _multiplier(strategy, kind)
    )


def _deadline(state: RetentionState, kp_type: KnowledgeType, anchor: datetime) -> str:
    days = _interval(
        state.stability_days,
        state.desired_retention,
        state.strategy_id,
        kp_type,
        *_curve_params(state),
    )
    if not state.review_count and not _COLD_DAYS[kp_type]:
        days = 0
    return (anchor + timedelta(days=days)).isoformat()


def _initial_difficulty(rating: int) -> float:
    return min(10.0, max(1.0, _W6[4] - math.exp(_W6[5] * (rating - 1)) + 1))


def _difficulty(state: RetentionState) -> float:
    return state.fsrs_difficulty or (state.difficulty * 9 + 1)


def _next_parameters(
    previous: RetentionState, rating: int, recall: float, elapsed: float
) -> tuple[float, float]:
    w = _W6
    if not previous.last_review_at:
        return _initial_difficulty(rating), w[rating - 1]
    d, s = _difficulty(previous), previous.stability_days
    damped = d - w[6] * (rating - 3) * (10 - d) / 9
    difficulty = w[7] * _initial_difficulty(4) + (1 - w[7]) * damped
    if elapsed < SAME_SESSION_DAYS:
        # Good repeats are handled by the caller. Hard/Again can shorten the interval.
        stability = s * math.exp(w[17] * (rating - 3 + w[18])) * s ** (-w[19])
    elif rating == 1:
        lapse = (
            w[11]
            * d ** (-w[12])
            * ((s + 1) ** w[13] - 1)
            * math.exp(w[14] * (1 - recall))
        )
        stability = min(lapse, s / math.exp(w[17] * w[18]))
    else:
        hard_penalty = w[15] if rating == 2 else 1.0
        gain = (
            math.exp(w[8])
            * (11 - d)
            * s ** (-w[9])
            * math.expm1(w[10] * (1 - recall))
            * hard_penalty
        )
        stability = s * (1 + gain)
    return min(10.0, max(1.0, difficulty)), min(36500.0, max(0.01, stability))


def initial_retention(
    kp_type: KnowledgeType,
    now: datetime,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
) -> RetentionState:
    now = _utc(now)
    state = RetentionState(
        fsrs_decay=_W6[20],
        stability_days=max(0.5, _COLD_DAYS[kp_type]),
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
    decay, factor = _curve_params(state)
    return (1 + factor * elapsed / state.stability_days) ** decay


def schedule_review(
    state: RetentionState | None,
    kp_type: KnowledgeType,
    verdict: Verdict,
    *,
    now: datetime,
    desired_retention: float | None = None,
    strategy_id: ReviewStrategyId = ReviewStrategyId.DAILY_LONG_TERM,
) -> RetentionState | None:
    verdict = Verdict(verdict)
    if verdict == Verdict.UNGRADED:
        return state
    if desired_retention is None:
        desired_retention = get_review_strategy(strategy_id).desired_retention
    validate_desired_retention(desired_retention)
    now = _utc(now)
    previous = state or initial_retention(kp_type, now, desired_retention)
    result = previous.model_copy(update={"algorithm": "fsrs6", "fsrs_decay": _W6[20]})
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

    result.strategy_id = strategy_id
    result.desired_retention = desired_retention
    result.last_scheduled_at = now.isoformat()
    result.scheduled_after_failure = verdict != Verdict.CORRECT
    d, result.stability_days = _next_parameters(
        previous, _RATING[verdict], retrievability(previous, now), elapsed
    )
    result.fsrs_difficulty = d
    result.difficulty = (d - 1) / 9
    if verdict == Verdict.CORRECT:
        result.consecutive_correct += 1
        result.consecutive_wrong = 0
        result.interval_index += 1
    else:
        result.consecutive_correct = 0
        result.consecutive_wrong += 1
        result.interval_index = max(0, previous.interval_index - 1)
        result.lapse_count += 1
    result.next_review_at = _deadline(result, kp_type, now)
    if last and elapsed < SAME_SESSION_DAYS and previous.next_review_at:
        result.next_review_at = min(
            previous.next_review_at, result.next_review_at, key=_parse
        )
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
        difficulty=(_difficulty(state) - 1) / 9,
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
    strategy_id: ReviewStrategyId = ReviewStrategyId.DAILY_LONG_TERM,
) -> RetentionState:
    validate_desired_retention(desired_retention)
    result = state.model_copy(
        update={
            "desired_retention": desired_retention,
            "strategy_id": strategy_id,
            "algorithm": "fsrs6",
            "fsrs_decay": _W6[20],
            "fsrs_difficulty": _difficulty(state),
        }
    )
    anchor = state.last_scheduled_at or state.last_review_at
    if anchor:
        result.next_review_at = _deadline(result, kp_type, _parse(anchor))
    elif state.next_review_at and _parse(state.next_review_at) > _utc(now):
        remaining = _parse(state.next_review_at) - _utc(now)
        ratio = _interval(1, desired_retention, strategy_id, kp_type) / _interval(
            1,
            state.desired_retention,
            state.strategy_id,
            kp_type,
            *_curve_params(state),
        )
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
