"""Generate an optional peer challenge from public teaching material."""

import json
import re
import unicodedata

from app.domain.models import (
    ContentBlockEnvelope,
    FeynmanPersonaPayload,
    KnowledgePoint,
)
from app.engine.llm_client import LLMCallOptions, LLMClient
from app.engine.memory_compressor import _PRIVATE
from app.engine.prompts import FEYNMAN_PERSONA_SYSTEM


async def generate_feynman_persona(
    client: LLMClient,
    block_id: str,
    kp: KnowledgePoint,
    source_chunks: list[dict],
    active_misconceptions: list[dict] | None = None,
) -> ContentBlockEnvelope:
    def compact(text: str) -> str:
        return (
            "".join(unicodedata.normalize("NFKC", text).casefold().split())
            .replace("**", "")
            .replace("`", "")
        )

    criteria = compact(kp.mastery_criteria)

    def check(text: str) -> None:
        normalized = compact(text)
        if (
            _PRIVATE.search(text)
            or _PRIVATE.search(normalized)
            or re.search(
                r"mastery_criteria|systemprompt|系统提示词|内部提示词",
                normalized,
                re.IGNORECASE,
            )
            or (
                len(kp.mastery_criteria.strip()) >= 8
                and criteria
                and criteria in normalized
            )
        ):
            raise ValueError("同伴材料不得包含内部字段或评审细则")

    def validate(payload: FeynmanPersonaPayload) -> None:
        for value in payload.model_dump().values():
            check(value)

    recent = sorted(
        (m for m in active_misconceptions or [] if not m.get("resolved")),
        key=lambda m: m.get("detected_at", ""),
        reverse=True,
    )
    material = {
        "knowledge_point": kp.model_dump(
            mode="json", include={"id", "name", "type", "summary"}
        ),
        "source_chunks": [
            {"heading": c["heading"], "text": c["text"]} for c in source_chunks
        ],
        "active_misconceptions": [
            {"tag": m["tag"], "description": m["description"]} for m in recent[:2]
        ],
    }
    content = json.dumps(material, ensure_ascii=False)
    check(content)
    payload, _ = await client.complete_json(
        [
            {"role": "system", "content": FEYNMAN_PERSONA_SYSTEM},
            {"role": "user", "content": content},
        ],
        FeynmanPersonaPayload,
        LLMCallOptions(thinking=False, max_tokens=512, json_mode=True),
        domain_validator=validate,
    )
    return ContentBlockEnvelope(
        block_id=block_id,
        type="feynman_persona",
        payload=payload.model_dump(mode="json"),
    )
