"""Text embeddings. Default: ``BAAI/bge-small-en-v1.5`` (384-d) on CPU.

bge models expect a short instruction in front of *queries* (not passages) for
retrieval. ``HashEmbedder`` is deterministic and offline, for tests and CI.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from typing import Any, Protocol

BGE_MODEL = "BAAI/bge-small-en-v1.5"
BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


class Embedder(Protocol):
    model_name: str
    dim: int

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class BgeEmbedder:
    dim = 384

    def __init__(self, model_name: str = BGE_MODEL) -> None:
        self.model_name = model_name
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, device="cpu")
        return self._model

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        vecs: Any = self._load().encode(list(texts), normalize_embeddings=True, batch_size=64)
        return [[float(x) for x in v] for v in vecs]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_passages([BGE_QUERY_INSTRUCTION + text])[0]


class HashEmbedder:
    """Bag of hashed word tokens, L2-normalised. Similar wording gives similar vectors."""

    model_name = "hash-384"
    dim = 384

    def _vec(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for tok in text.lower().split():
            h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "big")
            v[h % self.dim] += 1.0 if (h >> 32) & 1 else -1.0
        n = math.sqrt(sum(x * x for x in v)) or 1.0
        return [x / n for x in v]

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vec(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._vec(text)
