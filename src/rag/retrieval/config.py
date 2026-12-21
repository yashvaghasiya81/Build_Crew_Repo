"""Retrieval settings, read from `configs/rag_config.yaml`."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class RetrievalConfig:
    top_k: int = 8
    rrf_k: int = 60
    candidates_multiplier: int = 4
    hnsw_ef_search: int = 100
    hnsw_iterative_scan: str = "relaxed_order"
    excerpt_chars: int = 240
    # How many fused chunks the reranker scores (only when a reranker is enabled).
    rerank_candidates: int = 16

    def __post_init__(self) -> None:
        if self.top_k < 1 or self.candidates_multiplier < 1 or self.hnsw_ef_search < 1:
            raise ValueError("top_k, candidates_multiplier and hnsw_ef_search must be >= 1")
        if self.rerank_candidates < self.top_k:
            raise ValueError("rerank_candidates must be >= top_k")
        if self.hnsw_iterative_scan not in ("off", "relaxed_order", "strict_order"):
            raise ValueError(f"unknown hnsw_iterative_scan {self.hnsw_iterative_scan!r}")

    @property
    def candidates(self) -> int:
        """How many rows each search (semantic, keyword) fetches before fusion."""
        return self.top_k * self.candidates_multiplier

    @classmethod
    def from_yaml(cls, path: Path) -> "RetrievalConfig":
        with path.open(encoding="utf-8") as f:
            config: dict[str, Any] = yaml.safe_load(f) or {}
        r = config.get("retrieval") or {}
        return cls(
            top_k=int(r.get("top_k", cls.top_k)),
            rrf_k=int(r.get("rrf_k", cls.rrf_k)),
            candidates_multiplier=int(r.get("candidates_multiplier", cls.candidates_multiplier)),
            hnsw_ef_search=int(r.get("hnsw_ef_search", cls.hnsw_ef_search)),
            hnsw_iterative_scan=str(r.get("hnsw_iterative_scan", cls.hnsw_iterative_scan)),
            excerpt_chars=int(r.get("excerpt_chars", cls.excerpt_chars)),
            rerank_candidates=int(r.get("rerank_candidates", cls.rerank_candidates)),
        )
