from collections.abc import Collection, Mapping, Sequence

from .mastery import is_kp_mastered
from .models import (
    KnowledgePoint,
    KPState,
    LearningModule,
)
from .models import PathNodeAnnotation as Annotation

Modules = Sequence[LearningModule]
States = Mapping[str, KPState]


class DAGValidationError(ValueError):
    def __init__(self, code: str, kp_id: str, refs: Sequence[str] = ()):
        self.code = code
        self.kp_id = kp_id
        self.refs = tuple(refs)
        super().__init__(f"{code} at {kp_id}: {' -> '.join(refs)}")


def _points(modules: Modules) -> dict[str, KnowledgePoint]:
    points = {}
    for module in sorted(modules, key=lambda m: m.order):
        for kp in module.knowledge_points:
            if kp.id in points:
                raise DAGValidationError("duplicate_kp", kp.id)
            points[kp.id] = kp
    return points


def topological_order(modules: Modules) -> list[str]:
    """Deterministic DFS postorder, preserving module and prerequisite order."""
    points = _points(modules)
    order = []
    done = set()
    stack = []

    def visit(key: str):
        if key in done:
            return
        if key in stack:
            raise DAGValidationError("cycle", key, stack[stack.index(key) :] + [key])
        stack.append(key)
        for ref in points[key].prerequisite_ids:
            if ref == key:
                raise DAGValidationError("self_dependency", key, [ref])
            if ref not in points:
                raise DAGValidationError("unknown_prerequisite", key, [ref])
            visit(ref)
        stack.pop()
        done.add(key)
        order.append(key)

    for key in points:
        visit(key)
    return order


def validate_mastery_path_dag(
    modules: Modules, valid_chunk_ids: Collection[str] | None = None
) -> None:
    if not modules:
        raise DAGValidationError("empty_path", "path")
    topological_order(modules)
    if valid_chunk_ids is not None:
        valid = set(valid_chunk_ids)
        for kp in _points(modules).values():
            if not kp.source_chunk_ids:
                raise DAGValidationError("missing_source", kp.id)
            invalid = [ref for ref in kp.source_chunk_ids if ref not in valid]
            if invalid:
                raise DAGValidationError("unknown_source", kp.id, invalid)


def _mastered(points: Mapping[str, KnowledgePoint], states: States) -> set[str]:
    return {key for key, kp in points.items() if is_kp_mastered(kp, states[key])}


def find_ancestor_prerequisites(kp_id: str, modules: Modules) -> list[str]:
    points = _points(modules)
    if kp_id not in points:
        raise DAGValidationError("unknown_kp", kp_id)
    order = topological_order(modules)
    ancestors = set(points[kp_id].prerequisite_ids)
    for key in reversed(order):
        if key in ancestors:
            ancestors.update(points[key].prerequisite_ids)
    return [key for key in order if key in ancestors]


def find_unmastered_prerequisites(
    kp_id: str, modules: Modules, kp_states: States
) -> list[str]:
    points = _points(modules)
    return [
        ref
        for ref in points[kp_id].prerequisite_ids
        if not is_kp_mastered(points[ref], kp_states[ref])
    ]


def compute_path_annotations(
    modules: Modules,
    kp_states: States,
    active_kp_id: str | None,
    current_kp_id: str | None,
) -> dict[str, Annotation]:
    points = _points(modules)
    mastered = _mastered(points, kp_states)
    focus = {
        k for k in (active_kp_id, current_kp_id) if k in points and k not in mastered
    }
    recommended = {ref for k in focus for ref in points[k].prerequisite_ids}
    labels = {}
    for key, kp in points.items():
        if key in mastered:
            label = Annotation.MASTERED
        elif kp_states[key].deferred:
            label = Annotation.DEFERRED
        elif key == active_kp_id:
            label = Annotation.IN_PROGRESS
        elif not mastered.issuperset(kp.prerequisite_ids):
            label = Annotation.BLOCKED_BY_PREREQ
        elif key in recommended:
            label = Annotation.RECOMMENDED_PREREQ
        elif key == current_kp_id:
            label = Annotation.IN_PROGRESS
        else:
            label = Annotation.READY
        labels[key] = label
    return labels


def compute_course_progress(
    modules: Modules, kp_states: States
) -> tuple[float, bool, bool]:
    points = _points(modules)
    if not points:
        return 0.0, False, False
    mastered = _mastered(points, kp_states)
    remaining = points.keys() - mastered
    return (
        round(len(mastered) / len(points) * 100, 1),
        not remaining,
        bool(remaining) and all(kp_states[k].deferred for k in remaining),
    )
