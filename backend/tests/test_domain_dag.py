from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.domain.dag import (
    DAGValidationError,
    compute_course_progress,
    compute_path_annotations,
    find_unmastered_prerequisites,
    topological_order,
    validate_mastery_path_dag,
)
from app.domain.models import KnowledgePoint, KPState, LearningModule
from app.domain.policy import select_next_kp
from app.engine.llm_client import LLMCallOptions, OpenAICompatLLMClient


def module(*nodes):
    return LearningModule(
        id="m",
        name="m",
        objective="o",
        order=1,
        knowledge_points=[
            KnowledgePoint(
                id=key,
                name=key,
                type="memory",
                summary="s",
                mastery_criteria="c",
                prerequisite_ids=refs,
                source_chunk_ids=["source"],
            )
            for key, refs in nodes
        ],
    )


@pytest.mark.parametrize(
    "nodes,code",
    [
        ([("a", []), ("a", [])], "duplicate_kp"),
        ([("a", ["a"])], "self_dependency"),
        ([("a", ["b"])], "unknown_prerequisite"),
        ([("a", ["b"]), ("b", ["c"]), ("c", ["a"])], "cycle"),
    ],
)
def test_invalid_graph(nodes, code):
    with pytest.raises(DAGValidationError) as error:
        validate_mastery_path_dag([module(*nodes)])
    assert isinstance(error.value, ValueError)
    assert error.value.code == code and error.value.kp_id == "a"
    if code == "cycle":
        assert error.value.refs == ("a", "b", "c", "a")


@pytest.mark.parametrize("refs", [[], ["bad"], ["source", "bad"]])
def test_all_sources_must_be_real(refs):
    m = module(("a", []))
    m.knowledge_points[0].source_chunk_ids = refs
    with pytest.raises(DAGValidationError, match="source"):
        validate_mastery_path_dag([m], {"source"})


def test_annotations_progress_and_selection():
    modules = [
        module(("b", ["a"]), ("a", []), ("c", ["a"]), ("d", []), ("e", []), ("f", []))
    ]
    validate_mastery_path_dag(modules, {"source"})
    assert topological_order(modules) == list("abcdef")
    states = {k: KPState(kp_id=k) for k in "abcdef"}
    states["e"].deferred = True
    states["f"] = KPState(
        kp_id="f", learning_stage="mastered", independent_attempts=2, mastery_score=0.85
    )
    assert compute_path_annotations(modules, states, "b", "b") == {
        "a": "recommended_prereq",
        "b": "in_progress",
        "c": "blocked_by_prereq",
        "d": "ready",
        "e": "deferred",
        "f": "mastered",
    }
    assert find_unmastered_prerequisites("b", modules, states) == ["a"]
    assert compute_course_progress(modules, states) == (16.7, False, False)
    assert select_next_kp(modules, states) == "a"
    assert select_next_kp(modules, states, "a") == "d"
    states["a"].deferred = True
    assert select_next_kp(modules, states, "d") is None
    assert compute_course_progress([], {}) == (0, False, False)


async def test_dag_error_uses_existing_single_correction(monkeypatch):
    def completion(points):
        choice = SimpleNamespace(
            finish_reason="stop",
            message=SimpleNamespace(content=points.model_dump_json()),
        )
        return SimpleNamespace(model="fake", choices=[choice])

    sdk = OpenAICompatLLMClient(Settings(_env_file=None, llm_api_key="offline"))
    good = module(("a", []))
    create = AsyncMock(
        side_effect=[completion(module(("a", ["bad"]))), completion(good)]
    )
    monkeypatch.setattr(sdk._sdk.chat.completions, "create", create)
    try:
        result, metrics = await sdk.complete_json(
            [],
            LearningModule,
            LLMCallOptions(),
            domain_validator=lambda m: validate_mastery_path_dag([m], {"source"}),
        )
        assert result == good and metrics.retry_count == 1 and create.await_count == 2
        assert (
            "unknown_prerequisite"
            in create.await_args.kwargs["messages"][-1]["content"]
        )
    finally:
        await sdk.close()
