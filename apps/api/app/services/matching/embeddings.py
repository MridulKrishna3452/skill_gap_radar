"""Text embeddings for postings and resumes: all-MiniLM-L6-v2 (384-d), run locally with
fastembed (ONNX). Vectors are unit length, so cosine similarity is a dot product.

`Embedder` is a protocol so tests and offline tools can use a deterministic stand-in; the
real model is loaded once per process, lazily.
"""

import hashlib
import math
import re
import threading
from collections.abc import Sequence
from typing import Protocol

from app.core.config import Settings

# Embedding inputs are capped: the model reads at most 256 word pieces anyway.
MAX_CHARS = 2000


class Embedder(Protocol):
    model_name: str
    dim: int

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class FastEmbedEmbedder:
    def __init__(self, model_name: str, dim: int, cache_dir: str) -> None:
        self.model_name = model_name
        self.dim = dim
        self._cache_dir = cache_dir
        self._model: object | None = None
        self._lock = threading.Lock()

    def _load(self) -> object:
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding  # heavy import, only where it is used

                self._model = TextEmbedding(self.model_name, cache_dir=self._cache_dir)
            return self._model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        model = self._load()
        vectors = model.embed([t[:MAX_CHARS] for t in texts])  # type: ignore[attr-defined]
        out = [[float(x) for x in v] for v in vectors]
        for v in out:
            if len(v) != self.dim:
                raise ValueError(f"{self.model_name} returned {len(v)} dims, expected {self.dim}")
        return out


class HashingEmbedder:
    """Deterministic bag-of-words vectors (feature hashing). For tests and offline checks
    only: it has no semantics beyond shared words."""

    model_name = "hashing-test"

    def __init__(self, dim: int = 384) -> None:
        self.dim = dim

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out = []
        for text in texts:
            v = [0.0] * self.dim
            for word in re.findall(r"[a-z0-9+#.]+", text.lower()):
                h = int(hashlib.md5(word.encode(), usedforsecurity=False).hexdigest(), 16)
                v[h % self.dim] += 1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out


_default: FastEmbedEmbedder | None = None
_default_lock = threading.Lock()


def get_embedder(settings: Settings) -> Embedder:
    if settings.EMBEDDING_BACKEND == "hashing":
        return HashingEmbedder(settings.EMBEDDING_DIM)
    global _default
    with _default_lock:
        if _default is None or _default.model_name != settings.EMBEDDING_MODEL:
            _default = FastEmbedEmbedder(
                settings.EMBEDDING_MODEL, settings.EMBEDDING_DIM, settings.EMBEDDING_CACHE_DIR
            )
        return _default


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def posting_text(title: str, description: str, skills: Sequence[str]) -> str:
    """What a posting is embedded as: title, skill names, then the description."""
    parts = [title.strip()]
    if skills:
        parts.append("Skills: " + ", ".join(skills))
    parts.append(description.strip())
    return "\n".join(p for p in parts if p)[:MAX_CHARS]


def resume_text(skills: Sequence[str], sections: dict[str, str]) -> str:
    """What a resume is embedded as: its skills and the sections that describe work, never
    the header (name and contact details)."""
    parts = []
    if skills:
        parts.append("Skills: " + ", ".join(skills))
    for name in ("summary", "experience", "projects", "skills", "certifications"):
        if sections.get(name):
            parts.append(sections[name].strip())
    return "\n".join(parts)[:MAX_CHARS]
