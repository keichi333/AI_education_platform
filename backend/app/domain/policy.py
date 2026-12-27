from datetime import UTC, datetime

from .dag import (
    Modules,
    States,
    compute_course_progress,
    find_unmastered_prerequisites,
    topological_order,
)
from .mastery import is_kp_mastered
from .models import (
    AssessmentKind,
    KnowledgePoint,
    KnowledgeType,
    KPState,
    LearningStage,
    PolicyConstraints,
    RemediationFrame,
    SessionInteractionState,
)
from .models import TeachingAction as Action
from .scheduler import project_retention_public


def select_next_kp(
    modules: Modules, kp_states: States, exclude_kp_id: str | None = None
) -> str | None:
    points = {kp.id: kp for module in modules for kp in module.knowledge_points}
    for key in topological_order(modules):
        if (
            key == exclude_kp_id
            or kp_states[key].deferred
            or is_kp_mastered(points[key], kp_states[key])
        ):
            continue
        if not find_unmastered_prerequisites(key, modules, kp_states):
            return key
    return None


def branch_constraints() -> PolicyConstraints:
    """A side conversation cannot start a main assessment or advance a path."""
    return PolicyConstraints(
        allowed_actions=[Action.EXPLAIN_CONCEPT],
        recommended_action=Action.EXPLAIN_CONCEPT,
        mandatory_guidance=["仅回答锚点旁问，不推进主线，不出题或代答。"],
    )


def redirect_constraints() -> PolicyConstraints:
    """Use the explanation label only as a non-teaching bridge, even at the cap."""
    return PolicyConstraints(
        allowed_actions=[Action.EXPLAIN_CONCEPT],
        recommended_action=Action.EXPLAIN_CONCEPT,
        mandatory_guidance=["只做简短拉回，不展开教学或检验。"],
    )


def review_constraints() -> PolicyConstraints:
    """After completion, allow review without reopening the teaching loop."""
    return PolicyConstraints(
        allowed_actions=[Action.EXPLAIN_CONCEPT],
        recommended_action=Action.EXPLAIN_CONCEPT,
        mandatory_guidance=["课程已完成，仅回答学生的复习问题，不出新题或推进路径。"],
        course_completed=True,
    )


def clarification_constraints(
    interaction_state: SessionInteractionState,
) -> PolicyConstraints:
    """P0 permits clarification only. This cannot count as a teaching exposure."""
    if interaction_state not in ("awaiting_quiz", "awaiting_probe", "awaiting_retell"):
        raise ValueError("Clarification requires a pending interaction")
    return PolicyConstraints(
        allowed_actions=[Action.EXPLAIN_CONCEPT],
        recommended_action=Action.EXPLAIN_CONCEPT,
        mandatory_guidance=["仅澄清当前问题，保留原题，等待独立作答。"],
    )


def compute_policy_constraints(
    kp: KnowledgePoint,
    state: KPState,
    modules: Modules,
    kp_states: States,
    interaction_state: SessionInteractionState,
    teaching_strategy: str = "teach_first",
    remediation_frame: RemediationFrame | None = None,
    remediation_ready_to_return: bool = False,
    now: datetime | None = None,
) -> PolicyConstraints:
    """Evaluate priority rules before any planner, including deterministic fast paths."""
    if interaction_state != SessionInteractionState.IDLE:
        return PolicyConstraints(
            allowed_actions=[],
            recommended_action=None,
            course_completed=interaction_state == SessionInteractionState.COMPLETED,
            blocked_reasons=[f"会话状态 {interaction_state} 禁止普通规划"],
        )

    # The most recent assessment may not yet be reflected in the path snapshot.
    mastered = is_kp_mastered(kp, state)
    if remediation_frame and remediation_frame.prereq_kp_id == kp.id:
        if remediation_ready_to_return:
            return PolicyConstraints(
                allowed_actions=[
                    Action.ADVANCE_NEXT,
                    Action.POP_QUIZ,
                    Action.EXPLAIN_CONCEPT,
                ],
                recommended_action=Action.ADVANCE_NEXT,
                mandatory_guidance=[
                    "前置补学已达标，简短肯定并自然回归原知识点继续学习。"
                ],
            )
        if remediation_frame.initial_stage == LearningStage.MASTERED:
            actions = [Action.POP_QUIZ]
            if kp.type in (KnowledgeType.CONCEPT, KnowledgeType.DESIGN):
                actions.append(Action.FEYNMAN_RETELL)
            if state.consecutive_explains < 2:
                actions.append(Action.EXPLAIN_CONCEPT)
            return PolicyConstraints(
                allowed_actions=actions,
                recommended_action=Action.POP_QUIZ,
                blocked_reasons=["本次前置巩固尚未独立复核通过"],
                mandatory_guidance=[
                    f"正在为 {remediation_frame.origin_kp_id} 回溯巩固前置知识，请安排一次简短独立检验。"
                ],
                assessment_kind=AssessmentKind.RECALL
                if kp.type == KnowledgeType.MEMORY
                else AssessmentKind.APPLICATION,
            )
    states = {**kp_states, kp.id: state}
    _, completed, deferred = compute_course_progress(modules, states)
    if mastered and state.retention:
        retention = project_retention_public(
            state.retention, state, now or datetime.now(UTC)
        )
        if retention and retention.is_due:
            actions = [Action.POP_QUIZ, Action.EXPLAIN_CONCEPT]
            if not completed and not deferred:
                actions.append(Action.ADVANCE_NEXT)
            if kp.type in (KnowledgeType.CONCEPT, KnowledgeType.DESIGN):
                actions.append(Action.FEYNMAN_RETELL)
            return PolicyConstraints(
                allowed_actions=actions,
                recommended_action=Action.POP_QUIZ,
                is_retention_review=True,
                mandatory_guidance=[
                    "这个知识点已经掌握，现已到期，优先用一次简短独立检验巩固记忆。"
                ],
                assessment_kind=AssessmentKind.RECALL
                if kp.type == KnowledgeType.MEMORY
                else AssessmentKind.APPLICATION,
            )
    if completed:
        return PolicyConstraints(
            allowed_actions=[Action.ADVANCE_NEXT],
            recommended_action=Action.ADVANCE_NEXT,
            course_completed=True,
            mandatory_guidance=["全部知识点已掌握，仅收官，不再推进。"],
        )
    if deferred:
        return PolicyConstraints(
            allowed_actions=[Action.EXPLAIN_CONCEPT],
            recommended_action=Action.EXPLAIN_CONCEPT,
            all_remaining_deferred=True,
            mandatory_guidance=["仅提示选择暂缓节点恢复学习，不推进课程。"],
        )
    if mastered:
        return PolicyConstraints(
            allowed_actions=[
                Action.ADVANCE_NEXT,
                Action.POP_QUIZ,
                Action.EXPLAIN_CONCEPT,
            ],
            recommended_action=Action.ADVANCE_NEXT,
        )

    reasons = ["尚未掌握，禁止推进"]
    guidance = []
    needs_qualitative = (
        kp.type in (KnowledgeType.CONCEPT, KnowledgeType.DESIGN)
        and not state.qualitative_verified
    )
    quiz_kind = (
        AssessmentKind.RECALL
        if kp.type == KnowledgeType.MEMORY
        else AssessmentKind.APPLICATION
    )

    if state.consecutive_failures >= 2:
        prereqs = find_unmastered_prerequisites(kp.id, modules, states)
        if prereqs:
            actions = [Action.REMEDIATE_PREREQ, Action.EXPLAIN_CONCEPT, Action.POP_QUIZ]
            guidance.append("针对前置知识缺口安排补学：" + "、".join(prereqs))
        elif not state.rescue_explain_used:
            actions = [Action.EXPLAIN_CONCEPT, Action.POP_QUIZ]
            guidance.append("换角度分步举例，限一次补救讲解。")
        else:
            actions = [Action.POP_QUIZ]
            if needs_qualitative:
                actions.append(Action.FEYNMAN_RETELL)
            guidance.append("补救讲解已用完，降低检验难度。")
    elif state.learning_stage == LearningStage.NOT_STARTED and state.probe_count == 0:
        actions = [Action.EXPLAIN_CONCEPT, Action.DIAGNOSE_PROBE]
        if teaching_strategy == "probe_first":
            actions.reverse()
    else:
        actions = (
            [Action.SOCRATIC_QUESTION, Action.POP_QUIZ, Action.EXPLAIN_CONCEPT]
            if needs_qualitative
            else [Action.POP_QUIZ, Action.SOCRATIC_QUESTION, Action.EXPLAIN_CONCEPT]
        )
        if needs_qualitative:
            actions.insert(0, Action.FEYNMAN_RETELL)

    # P4 constrains both P5 and P6. Only P3 may override the explanation limit.
    if state.consecutive_failures < 2 and state.consecutive_explains >= 2:
        actions.remove(Action.EXPLAIN_CONCEPT)
        reasons.append("已连续讲解两轮，需主动检验")
    if state.turns_spent >= 8:
        guidance.append("尝试全新类比，或建议暂缓跳过。")
    return PolicyConstraints(
        allowed_actions=actions,
        recommended_action=actions[0],
        blocked_reasons=reasons,
        mandatory_guidance=guidance,
        assessment_kind=quiz_kind if Action.POP_QUIZ in actions else None,
    )
