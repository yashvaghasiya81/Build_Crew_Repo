"""Cross-encoder reranker (spec 003 FR-057, FR-058). Runs locally; no text leaves the machine.

It only scores the candidates it is given; `Retriever` drops anything else and falls back
to the fused order on any error.

Speed: the model is loaded once at startup (`warm`), inputs are cut to `max_length` tokens,
and pairs are scored in batches. Only the top `retrieval.rerank_candidates` fused chunks are
passed in, so the cost per question is bounded.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from rag.shared import RetrievedChunk


class CrossEncoderReranker:
    def __init__(
        self,
        model_name: str = "BAAI/bge-reranker-base",
        max_length: int = 256,
        batch_size: int = 16,
    ) -> None:
        self._model_name = model_name
        self._max_length = max_length
        self._batch_size = batch_size
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            # Imported here so the reranker loads torch only when it is enabled.
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(
                self._model_name, device="cpu", max_length=self._max_length
            )
        return self._model

    def warm(self) -> None:
        """Load the model and run one pair through it, so the first question is not slow."""
        self._load().predict([("warm up", "warm up")], show_progress_bar=False)

    def rerank(self, question: str, chunks: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
        if len(chunks) < 2:
            return list(chunks)
        scores = self._load().predict(
            [(question, c.text) for c in chunks],
            batch_size=self._batch_size,
            show_progress_bar=False,
        )
        order = sorted(range(len(chunks)), key=lambda i: float(scores[i]), reverse=True)
        return [chunks[i] for i in order]


def build_reranker(rag_config: Path) -> CrossEncoderReranker | None:
    """The reranker when `reranker.enabled` is true, else None (fused order is used)."""
    with rag_config.open(encoding="utf-8") as f:
        config: dict[str, Any] = yaml.safe_load(f) or {}
    r = config.get("reranker") or {}
    if not r.get("enabled", False):
        return None
    return CrossEncoderReranker(
        str(r.get("model", "BAAI/bge-reranker-base")),
        max_length=int(r.get("max_length", 256)),
        batch_size=int(r.get("batch_size", 16)),
    )
