"""Small OpenAI-compatible embedding backend for Amadeus' hybrid memory recall.

This module depends on the already-bundled numpy and requests packages.  It is
*not* the SQLite store itself: the existing ``memory_store.MemoryStore`` owns
schema, FTS5, locks and cache, and uses the embedder defined here for vector
backfills/query embeddings.  HTTP uses the same proxy helper as the other
network paths in the pet.

DeepSeek does not provide an embeddings endpoint.  A separate OpenAI-compatible
service (for example SiliconFlow with BAAI/bge-m3, or a local Ollama instance)
can be configured.  When it is disabled/unreachable, callers receive ``None``
and continue with keyword-only retrieval.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from typing import Any, Protocol, Sequence
from urllib.parse import urlparse

import numpy as np
import requests

from net_utils import system_proxies

DEFAULT_EMBEDDING_BASE_URL = "https://api.siliconflow.cn/v1"
DEFAULT_EMBEDDING_MODEL = "BAAI/bge-m3"
DEFAULT_EMBEDDING_TIMEOUT = 3.0
DEFAULT_EMBEDDING_MIN_SIMILARITY = 0.40
EMBEDDING_FAILURE_COOLDOWN_SECONDS = 30.0


class Embedder(Protocol):
    """Minimal backend interface used by the memory store."""

    @property
    def model_id(self) -> str: ...

    def embed_texts(self, texts: Sequence[str]) -> list[np.ndarray] | None: ...

    @property
    def last_error(self) -> str: ...


def is_valid_http_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def is_loopback_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".localhost")


def normalize_embedding(value: Any) -> np.ndarray | None:
    """Return a finite, L2-normalised float32 vector or None for bad input."""
    try:
        vec = np.asarray(value, dtype=np.float32).reshape(-1)
    except (TypeError, ValueError):
        return None
    if vec.size == 0 or not bool(np.all(np.isfinite(vec))):
        return None
    norm = float(np.linalg.norm(vec))
    if norm <= 1e-12:
        return None
    return (vec / norm).astype(np.float32, copy=False)


def pack_vector(value: Any) -> tuple[bytes, int]:
    """Normalise, store as L2-normalised float16, and return (blob, dim)."""
    vec = normalize_embedding(value)
    if vec is None:
        raise ValueError("embedding must be a non-empty finite vector")
    return vec.astype(np.float16).tobytes(), int(vec.shape[0])


def unpack_vector(blob: bytes, dimensions: int) -> np.ndarray | None:
    """Read a float16 blob, re-normalise after float16 rounding."""
    if not isinstance(blob, (bytes, bytearray, memoryview)) or not dimensions or dimensions <= 0:
        return None
    if len(blob) != int(dimensions) * 2:
        return None
    try:
        raw = np.frombuffer(blob, dtype=np.float16).astype(np.float32)
    except Exception:
        return None
    return normalize_embedding(raw)


def compose_embedding_text(summary: str, entities: str = "", tags: str = "") -> str:
    """Text sent to the embedding model for one memory row."""
    parts = [str(summary or "").strip()]
    if str(entities or "").strip():
        parts.append("entities: " + str(entities).strip())
    if str(tags or "").strip():
        parts.append("tags: " + str(tags).strip())
    return " | ".join(part for part in parts if part)


class OpenAICompatibleEmbedder:
    """POST /embeddings on any OpenAI-compatible service; fail open to None."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        *,
        timeout: float = DEFAULT_EMBEDDING_TIMEOUT,
        dimensions: int | None = None,
        failure_cooldown_seconds: float = EMBEDDING_FAILURE_COOLDOWN_SECONDS,
    ) -> None:
        self._api_key = str(api_key or "").strip()
        base = str(base_url or "").strip().rstrip("/")
        if base.endswith("/embeddings"):
            self.endpoint = base
        else:
            self.endpoint = base + "/embeddings"
        self.model = str(model or "").strip()
        self.timeout = max(0.2, min(float(timeout), 60.0))
        self.dimensions = int(dimensions) if dimensions else None
        self._failure_cooldown = max(0.0, float(failure_cooldown_seconds))
        self._retry_after = 0.0
        self._last_error = ""
        # Protects only the small cooldown/error state, never the HTTP call.
        self._state_lock = threading.Lock()

    @property
    def model_id(self) -> str:
        return f"{self.model}:{self.dimensions}" if self.dimensions else self.model

    @property
    def last_error(self) -> str:
        return self._last_error

    def _fail(self, message: str) -> None:
        with self._state_lock:
            self._last_error = message[:240]
            self._retry_after = max(
                self._retry_after, time.monotonic() + self._failure_cooldown
            )

    def embed_texts(self, texts: Sequence[str]) -> list[np.ndarray] | None:
        """Embed a batch.  Returns None on any failure; never raises to callers."""
        values = [str(text) for text in texts if str(text).strip()]
        if not values or len(values) != len(texts) or not self.endpoint or not self.model:
            return None
        # Take the lock only for the cooldown check.  The HTTP I/O below runs
        # without it, so a foreground recall never waits behind a backfill
        # batch; concurrent calls simply share the same stateless endpoint.
        with self._state_lock:
            if time.monotonic() < self._retry_after:
                return None
        payload: dict[str, Any] = {"model": self.model, "input": values}
        if self.dimensions:
            payload["dimensions"] = self.dimensions
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "AmadeusDesktopPet/1.4.3",
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            response = requests.post(
                self.endpoint,
                headers=headers,
                json=payload,
                timeout=(min(self.timeout, 5.0), self.timeout),
                proxies=system_proxies(),
            )
            if not (200 <= int(response.status_code) < 300):
                detail = ""
                try:
                    body = response.json()
                    error = body.get("error") if isinstance(body, dict) else None
                    if isinstance(error, dict):
                        detail = str(error.get("message") or error.get("code") or "")[:120]
                    elif error:
                        detail = str(error)[:120]
                except Exception:
                    detail = str(response.text or "")[:120]
                self._fail(
                    f"HTTP {response.status_code}" + (f": {detail}" if detail else "")
                )
                return None
            body = response.json()
            items = body.get("data") if isinstance(body, dict) else None
            if not isinstance(items, list) or len(items) != len(values):
                raise ValueError("embedding response count does not match input")
            try:
                items = sorted(items, key=lambda item: int(item["index"]))
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("embedding response lacks valid indexes") from exc
            vectors: list[np.ndarray] = []
            expected_dim: int | None = self.dimensions
            for item in items:
                vec = normalize_embedding(item.get("embedding"))
                if vec is None:
                    raise ValueError("embedding vector is invalid")
                if expected_dim is None:
                    expected_dim = int(vec.shape[0])
                if int(vec.shape[0]) != expected_dim:
                    raise ValueError("embedding vector dimensions are inconsistent")
                vectors.append(vec)
        except Exception as exc:
            # Network, SSL and response-decoding failures are all intended to
            # fail open to keyword-only retrieval.
            self._fail(f"{type(exc).__name__}: {str(exc)[:120]}")
            return None
        with self._state_lock:
            self._last_error = ""
            self._retry_after = 0.0
        return vectors


class CharNgramMockEmbedder:
    """Deterministic hashed character-bigram embedder for offline tests.

    Not for production relevance: it exists so the hybrid plumbing and storage
    can be tested without any API key or network access.
    """

    def __init__(self, dim: int = 256) -> None:
        self._dim = int(dim)
        self._last_error = ""

    @property
    def model_id(self) -> str:
        return f"mock-ngram:{self._dim}"

    @property
    def last_error(self) -> str:
        return self._last_error

    def embed_texts(self, texts: Sequence[str]) -> list[np.ndarray] | None:
        vectors: list[np.ndarray] = []
        for text in texts:
            clean = re.sub(r"\s+", "", str(text).lower())
            vec = np.zeros(self._dim, dtype=np.float32)
            grams = [clean[i : i + 2] for i in range(max(1, len(clean) - 1))]
            for gram in grams:
                digest = hashlib.blake2b(gram.encode("utf-8"), digest_size=4).digest()
                idx = int.from_bytes(digest, "little") % self._dim
                vec[idx] += 1.0
            normalized = normalize_embedding(vec)
            if normalized is None:
                return None
            vectors.append(normalized)
        return vectors


def build_embedder_from_config(config: dict[str, Any]) -> OpenAICompatibleEmbedder | None:
    """Return an active embedder only when the user enabled and configured it."""
    if config.get("embedding_enabled") is not True:
        return None
    base_url = str(config.get("embedding_base_url", "") or "").strip()
    model = str(config.get("embedding_model", "") or "").strip()
    api_key = str(config.get("embedding_api_key", "") or "").strip()
    if not base_url or not model or not is_valid_http_url(base_url):
        return None
    # Loopback services such as Ollama can legitimately need no API key.
    if not api_key and not is_loopback_url(base_url):
        return None
    try:
        timeout = float(config.get("embedding_timeout_seconds", DEFAULT_EMBEDDING_TIMEOUT))
    except (TypeError, ValueError):
        timeout = DEFAULT_EMBEDDING_TIMEOUT
    timeout = max(0.5, min(timeout, 30.0))
    raw_dimensions = config.get("embedding_dimensions")
    dimensions: int | None = None
    if raw_dimensions not in (None, "", 0, "0"):
        try:
            candidate = int(raw_dimensions)
            if 1 <= candidate <= 8192:
                dimensions = candidate
        except (TypeError, ValueError):
            dimensions = None
    try:
        # Unknown keyword is tolerated by the constructor signature for
        # embedders that want it; OpenAI-compatible APIs may ignore/accept it.
        return OpenAICompatibleEmbedder(
            api_key,
            base_url,
            model,
            timeout=timeout,
            dimensions=dimensions,
        )
    except Exception:
        return None
