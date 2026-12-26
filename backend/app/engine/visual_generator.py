"""Optional second pass over the completed explanation, never over private grading data."""

import json

from app.domain.models import (
    ContentBlockEnvelope,
    InteractiveWidgetPayload,
    StepSvgPayload,
    VisualMode,
)
from app.domain.visuals import validate_step_svg, validate_widget_payload
from app.engine import prompts
from app.engine.llm_client import LLMCallOptions, LLMClient


async def generate_visual(
    client: LLMClient,
    mode: VisualMode,
    block_id: str,
    context: dict,
    explanation: str,
    user_request: str | None,
) -> ContentBlockEnvelope:
    if mode == VisualMode.STEP_SVG:
        system, schema, validate, budget = (
            prompts.STEP_SVG_SYSTEM,
            StepSvgPayload,
            validate_step_svg,
            3072,
        )
    elif mode == VisualMode.INTERACTIVE_WIDGET:
        system, schema, validate, budget = (
            prompts.WIDGET_SYSTEM,
            InteractiveWidgetPayload,
            validate_widget_payload,
            4096,
        )
    else:
        raise ValueError("Unsupported visual mode")

    material = {
        key: context[key]
        for key in ("knowledge_point", "source_chunks", "prerequisite", "lineage")
        if key in context
    }
    material.update(explanation=explanation, user_request=user_request)
    payload, _ = await client.complete_json(
        [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(material, ensure_ascii=False)},
        ],
        schema,
        LLMCallOptions(thinking=False, json_mode=True, max_tokens=budget),
        domain_validator=validate,
    )
    return ContentBlockEnvelope(
        block_id=block_id, type=mode, payload=payload.model_dump(mode="json")
    )
