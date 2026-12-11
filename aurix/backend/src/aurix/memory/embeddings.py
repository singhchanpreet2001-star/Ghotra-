"""Local text embeddings for semantic memory search.

The model runs on the owner's machine (ONNX via `fastembed`), so memory content never leaves it for indexing.
It is optional: install with `pip install -e ".[semantic]"`. Without it, or while the model is still
downloading/loading, memory search falls back to keywords and the status page says so.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

log = logging.getLogger("aurix.embeddings")


class Embedder(Protocol):
    model_name: str

    def embed(self, texts: Sequence[str], kind: str) -> list[list[float]]:
        """kind is "query" (a search) or "passage" (a stored memory)."""
        ...


class FastEmbedder:
    def __init__(self, model_name: str, cache_dir: Path) -> None:
        from fastembed import TextEmbedding

        self.model_name = model_name
        cache_dir.mkdir(parents=True, exist_ok=True)
        self._model = TextEmbedding(model_name, cache_dir=str(cache_dir))
        # E5-family models are trained with these prefixes.
        self._prefixes = ("query: ", "passage: ") if "e5" in model_name.lower() else ("", "")

    def embed(self, texts: Sequence[str], kind: str) -> list[list[float]]:
        prefix = self._prefixes[0] if kind == "query" else self._prefixes[1]
        return [normalize([float(x) for x in v]) for v in self._model.embed([prefix + t for t in texts])]


def normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Vectors are stored normalized, so the dot product is the cosine similarity."""
    if len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b, strict=True))


class EmbeddingService:
    """Loads the embedder in the background and reports its state honestly.

    state: off (disabled in settings) | loading | ready | unavailable (not installed or failed; see detail)
    """

    def __init__(self, model_name: str, cache_dir: Path, enabled: bool = True, embedder: Embedder | None = None):
        self.model_name = model_name
        self.cache_dir = cache_dir
        self.embedder: Embedder | None = embedder
        self.state = "ready" if embedder else ("loading" if enabled else "off")
        self.detail = ""
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self.state == "loading" and self._task is None:
            self._task = asyncio.create_task(self._load())

    async def wait_ready(self) -> None:
        if self._task:
            await self._task

    async def _load(self) -> None:
        try:
            self.embedder = await asyncio.to_thread(FastEmbedder, self.model_name, self.cache_dir)
            self.state, self.detail = "ready", ""
            log.info("semantic memory ready (%s)", self.model_name)
        except ImportError:
            self.state = "unavailable"
            self.detail = 'the semantic extra is not installed (pip install -e ".[semantic]")'
            log.info("semantic memory unavailable: %s", self.detail)
        except Exception as e:  # download or model errors; keyword search keeps working
            self.state = "unavailable"
            self.detail = f"model could not be loaded: {type(e).__name__}: {str(e)[:200]}"
            log.warning("semantic memory unavailable: %s", self.detail)

    @property
    def ready(self) -> bool:
        return self.state == "ready" and self.embedder is not None

    async def embed(self, texts: Sequence[str], kind: str) -> list[list[float]] | None:
        if not self.ready or not texts:
            return None
        try:
            return await asyncio.to_thread(self.embedder.embed, list(texts), kind)  # type: ignore[union-attr]
        except Exception:
            log.exception("embedding failed")
            return None

    def status(self) -> dict[str, Any]:
        return {"state": self.state, "model": self.model_name, "detail": self.detail}
