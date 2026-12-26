"""Render a committed retell assessment without changing its verdict."""

import json
from xml.etree import ElementTree

from app.domain.models import (
    ContentBlockEnvelope,
    FeynmanDiffPayload,
    GradeResult,
    KnowledgePoint,
    Verdict,
)
from app.domain.visuals import validate_svg_markup
from app.engine.llm_client import LLMCallOptions, LLMClient
from app.engine.prompts import FEYNMAN_DIFF_SYSTEM


def _view_box(svg: str) -> tuple[float, ...]:
    box = ElementTree.fromstring(svg).attrib["viewBox"]
    return tuple(map(float, box.replace(",", " ").split()))


async def generate_feynman_diff(
    client: LLMClient,
    block_id: str,
    kp: KnowledgePoint,
    source_chunks: list,
    retelling: str,
    grade: GradeResult,
) -> ContentBlockEnvelope:
    def validate(payload: FeynmanDiffPayload) -> None:
        if payload.verdict != grade.verdict:
            raise ValueError(f"verdict 必须与既有评审一致，保持 {grade.verdict.value}")
        validate_svg_markup(payload.learner_model_svg)
        if payload.standard_model_svg is not None:
            validate_svg_markup(payload.standard_model_svg)
            if _view_box(payload.learner_model_svg) != _view_box(
                payload.standard_model_svg
            ):
                raise ValueError("两张图必须沿用相同的 viewBox")
        if grade.verdict == Verdict.CORRECT and (
            payload.missing_points or payload.misconceptions
        ):
            raise ValueError("全对时遗漏与误解列表必须为空")

    material = {
        "knowledge_point": kp.model_dump(mode="json", exclude={"mastery_criteria"}),
        "source_chunks": source_chunks,
        "retelling": retelling,
        "verdict": grade.verdict,
        "feedback_md": grade.feedback_md,
        "misconception_tag": grade.misconception_tag,
    }
    payload, _ = await client.complete_json(
        [
            {"role": "system", "content": FEYNMAN_DIFF_SYSTEM},
            {"role": "user", "content": json.dumps(material, ensure_ascii=False)},
        ],
        FeynmanDiffPayload,
        LLMCallOptions(thinking=False, max_tokens=4096, json_mode=True),
        domain_validator=validate,
    )
    return ContentBlockEnvelope(
        block_id=block_id, type="feynman_diff", payload=payload.model_dump(mode="json")
    )
