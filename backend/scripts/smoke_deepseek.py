"""From backend/: uv run python -m scripts.smoke_deepseek"""

import asyncio
from typing import Literal

from openai import OpenAIError
from pydantic import BaseModel

from app.config import Settings
from app.engine.llm_client import (
    LLMCallOptions,
    OpenAICompatLLMClient,
    StructuredOutputError,
)


class Check(BaseModel):
    status: Literal["ok"]


async def main() -> None:
    settings = Settings()
    if not settings.llm_api_key:
        raise SystemExit("Configure LLM_API_KEY first.")
    client = OpenAICompatLLMClient(settings)
    try:
        _, metrics = await client.complete_json(
            [{"role": "user", "content": 'Return only this JSON: {"status":"ok"}'}],
            Check,
            LLMCallOptions(json_mode=True, max_tokens=64),
        )
        print("JSON OK", metrics)
        text = "".join(
            [
                s
                async for s in client.stream_text(
                    [{"role": "user", "content": "Reply with OK only."}],
                    LLMCallOptions(max_tokens=32),
                )
            ]
        )
        if not text.strip():
            raise SystemExit("Empty stream")
        print("Stream OK")
    except (OpenAIError, StructuredOutputError, RuntimeError) as exc:
        raise SystemExit(
            f"Smoke failed: {type(exc).__name__}, HTTP {getattr(exc, 'status_code', None)}"
        ) from None
    finally:
        await client.close()


if __name__ == "__main__":
    asyncio.run(main())
