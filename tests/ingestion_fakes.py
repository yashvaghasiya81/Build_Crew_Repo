"""Test doubles for ingestion (spec 002), shared by `tests/conftest.py` and
`tests/unit/ingestion/conftest.py`.

`FakeEmbedder` satisfies `rag.shared.embeddings.Embedder` without loading a model:
vectors are derived from a hash of the text (same text -> same vector, different text ->
almost surely a different vector), and every whitespace-separated word is one token.
"""

import hashlib
import math
import re
import struct
from collections.abc import Sequence

_WORD = re.compile(r"\S+")


class FakeEmbedder:
    """Deterministic `Embedder`: 384-dim, L2-normalised hash vectors, one token per word.

    `embedded` records every text passed to `embed`, in order, so tests can check that an
    unchanged document is not re-embedded.
    """

    def __init__(self, max_tokens: int = 510, dim: int = 384) -> None:
        if max_tokens < 1:
            raise ValueError("max_tokens must be at least 1")
        self.dim = dim
        self.max_tokens = max_tokens
        self.embedded: list[str] = []

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        self.embedded.extend(texts)
        return [self._vector(t) for t in texts]

    def token_offsets(self, text: str) -> list[tuple[int, int]]:
        return [(m.start(), m.end()) for m in _WORD.finditer(text)]

    def _vector(self, text: str) -> list[float]:
        raw: list[float] = []
        counter = 0
        while len(raw) < self.dim:
            digest = hashlib.sha256(f"{counter}:{text}".encode()).digest()
            # 8 unsigned 32-bit ints per digest, mapped to [-1, 1].
            raw.extend(x / 0x7FFF_FFFF - 1.0 for x in struct.unpack(">8I", digest))
            counter += 1
        raw = raw[: self.dim]
        norm = math.sqrt(sum(x * x for x in raw)) or 1.0
        return [x / norm for x in raw]
