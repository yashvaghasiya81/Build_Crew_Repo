"""Routing scorers (spec 005 FR-020): accuracy, per-route precision and recall, confusion matrix."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

ROUTES = ("vector", "sql", "both", "unclear", "refused", "catalog", "overview")


def accuracy(pairs: Iterable[tuple[str, str]]) -> float | None:
    """`pairs` are (expected, actual). None when there is nothing to score."""
    items = list(pairs)
    if not items:
        return None
    return sum(1 for e, a in items if e == a) / len(items)


def confusion_matrix(pairs: Iterable[tuple[str, str]]) -> dict[str, dict[str, int]]:
    """matrix[expected][actual] = count, over the five routes."""
    counts: Counter[tuple[str, str]] = Counter(pairs)
    return {e: {a: counts[(e, a)] for a in ROUTES} for e in ROUTES}


def per_route(pairs: Iterable[tuple[str, str]]) -> dict[str, dict[str, float | None]]:
    items = list(pairs)
    out: dict[str, dict[str, float | None]] = {}
    for route in ROUTES:
        tp = sum(1 for e, a in items if e == route and a == route)
        predicted = sum(1 for _, a in items if a == route)
        expected = sum(1 for e, _ in items if e == route)
        out[route] = {
            "precision": tp / predicted if predicted else None,
            "recall": tp / expected if expected else None,
        }
    return out
