"""Reciprocal rank fusion of ranked chunk lists (spec 003 FR-017)."""

import uuid
from collections.abc import Sequence
from dataclasses import replace

from rag.shared import RetrievedChunk


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[RetrievedChunk]], k: int, rrf_k: int = 60
) -> list[RetrievedChunk]:
    """Fuse lists by summing 1 / (rrf_k + rank) per chunk; return the top `k`, re-ranked.

    Ties keep first-seen order (earlier lists first), so the result is deterministic.
    Only chunks present in the inputs can come out: fusion never adds a chunk.
    """
    scores: dict[uuid.UUID, float] = {}
    first: dict[uuid.UUID, RetrievedChunk] = {}
    for ranked in ranked_lists:
        for position, item in enumerate(ranked, start=1):
            scores[item.chunk_id] = scores.get(item.chunk_id, 0.0) + 1.0 / (rrf_k + position)
            first.setdefault(item.chunk_id, item)
    order = sorted(first, key=lambda cid: -scores[cid])  # stable: ties keep first-seen order
    return [replace(first[cid], rank=rank) for rank, cid in enumerate(order[:k], start=1)]
