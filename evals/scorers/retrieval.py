"""Retrieval scorers (spec 005 FR-021): recall@k, precision@k, MRR, nDCG@k, hit rate.

Relevance is binary: a chunk is relevant when it belongs to one of the expected documents."""

from __future__ import annotations

import math
from collections.abc import Collection, Sequence
from typing import Any


def recall_at_k(retrieved: Sequence[Any], relevant: Collection[Any], k: int) -> float | None:
    if not relevant:
        return None
    return len(set(retrieved[:k]) & set(relevant)) / len(relevant)


def precision_at_k(retrieved: Sequence[Any], relevant: Collection[Any], k: int) -> float | None:
    if not relevant:
        return None
    return len(set(retrieved[:k]) & set(relevant)) / k


def reciprocal_rank(retrieved: Sequence[Any], relevant: Collection[Any]) -> float | None:
    if not relevant:
        return None
    for rank, chunk in enumerate(retrieved, start=1):
        if chunk in relevant:
            return 1.0 / rank
    return 0.0


def ndcg_at_k(retrieved: Sequence[Any], relevant: Collection[Any], k: int) -> float | None:
    if not relevant:
        return None
    dcg = sum(
        1.0 / math.log2(rank + 1)
        for rank, chunk in enumerate(retrieved[:k], start=1)
        if chunk in relevant
    )
    ideal = sum(1.0 / math.log2(rank + 1) for rank in range(1, min(len(relevant), k) + 1))
    return dcg / ideal if ideal else None


def hit_rate(retrieved: Sequence[Any], relevant: Collection[Any], k: int) -> float | None:
    if not relevant:
        return None
    return 1.0 if set(retrieved[:k]) & set(relevant) else 0.0


def mean(values: Sequence[float | None]) -> float | None:
    scored = [v for v in values if v is not None]
    return sum(scored) / len(scored) if scored else None
