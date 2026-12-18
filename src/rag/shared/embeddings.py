"""The one shared text embedder (spec 002, FR-018, FR-019).

Ingestion, retrieval and the semantic cache all embed through `get_embedder()`, so a
question and the chunks it is compared with always come from the same model. The model
runs locally; no text leaves the machine (data policy).
"""

import logging
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

import yaml

from rag.shared.settings import REPO_ROOT

RAG_CONFIG = REPO_ROOT / "configs" / "rag_config.yaml"

# Room for the [CLS] and [SEP] tokens the model adds around every input.
_SPECIAL_TOKENS = 2


class Embedder(Protocol):
    """Turns text into fixed-size, L2-normalised vectors."""

    dim: int
    max_tokens: int  # most content tokens one input may hold without truncation

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...

    def token_offsets(self, text: str) -> list[tuple[int, int]]:
        """Character spans of the model's tokens in `text`, special tokens excluded."""
        ...


class SentenceTransformerEmbedder:
    """`Embedder` backed by a local sentence-transformers model."""

    def __init__(self, model_name: str, dim: int) -> None:
        # Imported here so modules that only need the Protocol don't load torch.
        from sentence_transformers import SentenceTransformer

        logging.getLogger("sentence_transformers").setLevel(logging.WARNING)
        self._model = SentenceTransformer(model_name, device="cpu")
        actual = self._model.get_sentence_embedding_dimension()
        if actual != dim:
            raise ValueError(f"embedding model gives {actual} dimensions, config says {dim}")
        self.dim = dim
        max_seq_length = self._model.max_seq_length
        if max_seq_length is None:
            raise ValueError(f"embedding model {model_name} has no max_seq_length")
        self.max_tokens = int(max_seq_length) - _SPECIAL_TOKENS
        self._tokenizer: Any = self._model.tokenizer

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._model.encode(
            list(texts), normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False
        )
        return [[float(x) for x in row] for row in vectors]

    def token_offsets(self, text: str) -> list[tuple[int, int]]:
        if not text:
            return []
        encoded = self._tokenizer(
            text,
            add_special_tokens=False,
            return_offsets_mapping=True,
            truncation=False,
            verbose=False,
        )
        return [(int(s), int(e)) for s, e in encoded["offset_mapping"] if e > s]


def load_embedding_config(path: Path = RAG_CONFIG) -> tuple[str, int]:
    """(model name, dimension) from `configs/rag_config.yaml`."""
    with path.open(encoding="utf-8") as f:
        config = yaml.safe_load(f)
    embedding = config["embedding"]
    return str(embedding["model"]), int(embedding["dim"])


@lru_cache(maxsize=1)
def get_embedder() -> Embedder:
    """The process-wide embedder, loaded once."""
    model, dim = load_embedding_config()
    return SentenceTransformerEmbedder(model, dim)
