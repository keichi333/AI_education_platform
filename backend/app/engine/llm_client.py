import json
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Protocol, TypeVar

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam
from pydantic import BaseModel, ValidationError

from app.config import Settings

T = TypeVar("T", bound=BaseModel)
Messages = Sequence[ChatCompletionMessageParam]


@dataclass(frozen=True)
class LLMCallOptions:
    thinking: bool = False
    temperature: float | None = 0.2
    max_tokens: int = 2048
    json_mode: bool = False


@dataclass(frozen=True)
class LLMCallMetrics:
    model: str
    duration_ms: int
    retry_count: int
    finish_reason: str | None


@dataclass(frozen=True)
class LLMResult:
    content: str
    metrics: LLMCallMetrics


class StructuredOutputError(ValueError):
    def __init__(self, reason: str, metrics: LLMCallMetrics):
        self.metrics = metrics
        super().__init__(f"Invalid structured output after one correction: {reason}")


class LLMClient(Protocol):
    async def complete_json(
        self,
        messages: Messages,
        schema_model: type[T],
        options: LLMCallOptions,
        domain_validator: Callable[[T], None] | None = None,
    ) -> tuple[T, LLMCallMetrics]: ...

    def stream_text(
        self, messages: Messages, options: LLMCallOptions
    ) -> AsyncIterator[str]: ...


def extract_json_payload(raw: str) -> str:
    """Decode just the first object, respecting nested braces, escapes and code fences."""
    if not raw.strip():
        raise ValueError("Empty model response")
    start = raw.find("{")
    if start < 0:
        raise ValueError("Missing JSON object")
    _, end = json.JSONDecoder().raw_decode(raw, start)
    return raw[start:end]


def _parameters(options: LLMCallOptions) -> dict:
    mode = "enabled" if options.thinking else "disabled"
    params = {
        "max_tokens": options.max_tokens,
        "extra_body": {"thinking": {"type": mode}},
    }
    if not options.thinking and options.temperature is not None:
        params["temperature"] = options.temperature
    if options.json_mode:
        params["response_format"] = {"type": "json_object"}
    return params


class OpenAICompatLLMClient:
    def __init__(self, settings: Settings, *, model: str | None = None):
        if not settings.llm_api_key:
            raise ValueError("Missing LLM_API_KEY")
        self.model = model or settings.llm_model
        self._sdk = AsyncOpenAI(
            api_key=settings.llm_api_key.get_secret_value(),
            base_url=settings.llm_base_url,
            timeout=60,
            max_retries=0,
        )

    async def close(self) -> None:
        await self._sdk.close()

    async def complete_json(
        self,
        messages: Messages,
        schema_model: type[T],
        options: LLMCallOptions,
        domain_validator: Callable[[T], None] | None = None,
    ) -> tuple[T, LLMCallMetrics]:
        """Validators signal invalid domain data by raising ValueError."""
        history = list(messages)
        started = perf_counter()
        for retry in range(2):
            response = await self._sdk.chat.completions.create(
                model=self.model, messages=history, **_parameters(options)
            )
            choice = response.choices[0] if response.choices else None
            metrics = LLMCallMetrics(
                model=response.model or self.model,
                duration_ms=round((perf_counter() - started) * 1000),
                retry_count=retry,
                finish_reason=choice.finish_reason if choice else None,
            )
            result = LLMResult(
                (choice.message.content or "") if choice else "", metrics
            )
            try:
                if metrics.finish_reason == "length":
                    raise ValueError(
                        "Output truncated. Shorten the JSON to fit the token budget."
                    )
                obj = schema_model.model_validate_json(
                    extract_json_payload(result.content)
                )
                if domain_validator:
                    domain_validator(obj)
                return obj, metrics
            except ValueError as exc:
                if isinstance(exc, ValidationError):
                    reason = str(
                        exc.errors(
                            include_input=False,
                            include_url=False,
                            include_context=False,
                        )
                    )
                else:
                    reason = str(exc)
                if retry:
                    raise StructuredOutputError(reason[:800], metrics) from None
                if result.content.strip():
                    history.append({"role": "assistant", "content": result.content})
                history.append(
                    {
                        "role": "user",
                        "content": f"请修正下列错误，只返回完整的 JSON 对象。错误信息：{reason[:800]}",
                    }
                )
        raise AssertionError("unreachable")

    async def stream_text(
        self, messages: Messages, options: LLMCallOptions
    ) -> AsyncIterator[str]:
        stream = await self._sdk.chat.completions.create(
            model=self.model, messages=messages, stream=True, **_parameters(options)
        )
        finished = False
        async with stream:
            async for chunk in stream:
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if choice.delta.content:
                    yield choice.delta.content
                if choice.finish_reason is not None:
                    if choice.finish_reason != "stop":
                        raise RuntimeError(
                            f"Generation interrupted: {choice.finish_reason}"
                        )
                    finished = True
        if not finished:
            raise RuntimeError("Stream ended without a stop signal")
