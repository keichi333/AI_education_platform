"""Pure operations on a session's prerequisite stack."""

from .dag import Modules, States, find_ancestor_prerequisites
from .mastery import is_kp_mastered
from .models import (
    KnowledgePoint,
    KPState,
    LearningStage,
    RemediationFrame,
    RemediationReason,
)

MAX_REMEDIATION_DEPTH = 5


class RemediationError(ValueError):
    pass


class RemediationConflict(RemediationError):
    """The operation conflicts with the current stack."""


def push_remediation_frame(
    stack: list[RemediationFrame],
    origin_kp_id: str,
    prereq_kp_id: str,
    modules: Modules,
    kp_states: States,
    reason: RemediationReason,
    trigger_detail: str = "",
    pushed_at: str = "",
) -> list[RemediationFrame]:
    if len(stack) >= MAX_REMEDIATION_DEPTH:
        raise RemediationConflict("补学最多嵌套五层")
    if origin_kp_id == prereq_kp_id or any(
        prereq_kp_id in (frame.origin_kp_id, frame.prereq_kp_id) for frame in stack
    ):
        raise RemediationConflict("不能重复回溯当前节点或栈中节点")
    ids = {kp.id for module in modules for kp in module.knowledge_points}
    if not {origin_kp_id, prereq_kp_id} <= ids or prereq_kp_id not in kp_states:
        raise RemediationError("知识点不属于当前路径")
    if prereq_kp_id not in find_ancestor_prerequisites(origin_kp_id, modules):
        raise RemediationError("补学目标必须是当前知识点的前置祖先")
    frame = RemediationFrame(
        origin_kp_id=origin_kp_id,
        prereq_kp_id=prereq_kp_id,
        reason=reason,
        trigger_detail=trigger_detail,
        initial_stage=kp_states[prereq_kp_id].learning_stage,
        pushed_at=pushed_at,
    )
    return [*stack, frame]


def pop_remediation_frame(
    stack: list[RemediationFrame],
) -> tuple[RemediationFrame, list[RemediationFrame]]:
    if not stack:
        raise RemediationConflict("当前没有待返回的补学节点")
    return stack[-1], stack[:-1]


def is_remediation_ready_to_return(
    frame: RemediationFrame,
    prereq_kp: KnowledgePoint,
    prereq_state: KPState,
    independent_pass_since_push: bool,
) -> bool:
    if frame.initial_stage == LearningStage.MASTERED:
        return independent_pass_since_push
    return is_kp_mastered(prereq_kp, prereq_state)
