"""Optional, privacy-filtered embeddings. Call only outside database transactions."""

import asyncio
import math
import struct
import threading
import time
from collections.abc import Sequence

from openai import AsyncOpenAI

from app.config import Settings
from app.engine.memory_compressor import _PRIVATE


def pack_vector(vec: Sequence[float]) -> bytes:
    return struct.pack(f"<{len(vec)}f", *vec)


def unpack_vector(blob: bytes) -> tuple[float, ...]:
    return struct.unpack(f"<{len(blob) // 4}f", blob)


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    if len(a) != len(b):
        return 0.0
    norm = math.sqrt(math.sumprod(a, a) * math.sumprod(b, b))
    if not norm or not math.isfinite(norm):
        return 0.0
    return max(-1.0, min(1.0, math.sumprod(a, b) / norm))


def _allowed(text: str) -> bool:
    return bool(text.strip()) and not _PRIVATE.search(text)


class EmbeddingClient:
    def __init__(
        self,
        provider: str = "local",
        model: str = "BAAI/bge-small-zh-v1.5",
        cache_dir: str = "data/runtime/models",
        api_key: str = "",
        base_url: str = "",
    ):
        self.provider = provider
        self.model = model
        self.cache_dir = cache_dir
        self._api_key = api_key
        self._base_url = base_url
        self._local = None
        self._lock = threading.Lock()
        self._retry_after = 0.0
        self._remote: AsyncOpenAI | None = None

    @classmethod
    def from_settings(cls, settings: Settings):
        return cls(
            settings.embedding_provider,
            settings.embedding_model,
            settings.embedding_cache_dir,
            settings.embedding_api_key.get_secret_value(),
            settings.embedding_base_url,
        )

    async def close(self):
        if self._remote is not None:
            await self._remote.close()

    def _infer(self, texts: list[str]):
        with self._lock:
            if self._local is None:
                if time.monotonic() < self._retry_after:
                    return []
                try:
                    from fastembed import TextEmbedding

                    self._local = TextEmbedding(
                        model_name=self.model, cache_dir=self.cache_dir
                    )
                except Exception:
                    self._retry_after = time.monotonic() + 60
                    raise
        return list(self._local.embed(texts))

    async def _request(self, texts: list[str]):
        if self._remote is None:
            if not self._api_key and not self._base_url:
                return []
            self._remote = AsyncOpenAI(
                api_key=self._api_key or "unused",
                base_url=self._base_url or "https://api.openai.com/v1",
                max_retries=0,
            )
        response = await self._remote.embeddings.create(model=self.model, input=texts)
        return [
            row.embedding for row in sorted(response.data, key=lambda row: row.index)
        ]

    async def embed(self, text: str) -> list[float] | None:
        return (await self.embed_many([text]))[0]

    async def embed_many(self, texts: list[str]) -> list[list[float] | None]:
        result = [None] * len(texts)
        if self.provider == "disabled":
            return result
        indices = [i for i, text in enumerate(texts) if _allowed(text)]
        if not indices:
            return result
        clean = [texts[i].strip() for i in indices]
        try:
            async with asyncio.timeout(10):
                if self.provider == "local":
                    vectors = await asyncio.to_thread(self._infer, clean)
                elif self.provider == "openai":
                    vectors = await self._request(clean)
                else:
                    return result
            for i, vec in zip(indices, vectors, strict=True):
                values = list(map(float, vec))
                if values and all(
                    math.isfinite(x) and abs(x) <= 3.4028234e38 for x in values
                ):
                    result[i] = values
        except Exception:  # noqa: BLE001 - provider errors must fall back to lexical search
            return [None] * len(texts)
        return result


async def safe_embed(embedder: EmbeddingClient | None, text: str) -> list[float] | None:
    """Guard the service boundary even for injected providers."""
    if embedder is None or not _allowed(text):
        return None
    try:
        return await embedder.embed(text)
    except Exception:  # noqa: BLE001 - isolate injected providers
        return None


async def embed_entries(embedder: EmbeddingClient | None, texts: list[str]) -> dict:
    clean = list(dict.fromkeys(text for text in texts if _allowed(text)))
    if embedder is None or not clean:
        return {}
    try:
        return dict(zip(clean, await embedder.embed_many(clean), strict=True))
    except Exception:  # noqa: BLE001 - indexing must not abort the caller’s transaction
        return {}
