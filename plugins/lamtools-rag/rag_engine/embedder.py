"""Shared local embedding with explicit BM25-only fallback."""
from __future__ import annotations

import logging
import math
import threading
import time

from .schema import EMB_DIM

_logger = logging.getLogger(__name__)
_RETRY_DELAY = 60.0
_SHARED: dict[str, Embedder] = {}
_SHARED_LOCK = threading.Lock()


def _shared_instance(source: str) -> Embedder:
    with _SHARED_LOCK:
        if source not in _SHARED:
            _SHARED[source] = Embedder(source)
        return _SHARED[source]


class Embedder:
    def __init__(self, source: str = "local") -> None:
        self._source = source
        self._model = None
        self._busy = threading.Lock()
        self._state = threading.Lock()
        self._retry_after = 0.0
        self._error = ""
        self._attempts = 0
        self._failures = 0

    @property
    def source(self) -> str:
        return self._source

    @property
    def error(self) -> str:
        with self._state:
            return self._error

    @property
    def stats(self) -> dict:
        """Reading diagnostics does not load weights, download, or do inference."""
        with self._state:
            return {
                "source": self._source,
                "available": self._model is not None and self._retry_after <= time.monotonic(),
                "attempts": self._attempts,
                "failures": self._failures,
                "last_error": self._error,
                "cooldown": self._retry_after > time.monotonic(),
            }

    def available(self) -> bool:
        return bool(self.stats["available"])

    def _failed(self, error: str) -> None:
        with self._state:
            self._failures += 1
            self._error = error
            self._retry_after = time.monotonic() + _RETRY_DELAY

    def embed(self, texts: list[str]) -> list[list[float]] | None:
        """One initialization/inference per source at a time; busy readers fall back."""
        if not texts:
            return []
        if self._source != "local":
            if self._source != "none":
                with self._state:
                    self._error = "未配置 API 向量适配，使用全文检索"
            return None
        if not self._busy.acquire(blocking=False):
            return None
        try:
            with self._state:
                if self._retry_after > time.monotonic():
                    return None
                self._attempts += 1
                model = self._model
            try:
                if model is None:
                    from fastembed import TextEmbedding

                    model = TextEmbedding(
                        model_name="BAAI/bge-small-zh-v1.5",
                        max_length=512,
                        providers=["CPUExecutionProvider"],
                    )
                    with self._state:
                        self._model = model
                vectors = [list(map(float, v)) for v in model.embed(texts)]
                if len(vectors) != len(texts) or any(
                    len(v) != EMB_DIM or not all(math.isfinite(x) for x in v) for v in vectors
                ):
                    raise ValueError("embedding output shape or values were invalid")
            except Exception as exc:
                self._failed(type(exc).__name__)
                _logger.warning("[rag] embedding unavailable; using BM25 (%s)", type(exc).__name__)
                return None
            with self._state:
                self._retry_after = 0.0
                self._error = ""
            return vectors
        finally:
            self._busy.release()
