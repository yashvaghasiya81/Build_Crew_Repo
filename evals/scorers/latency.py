"""Ops scorers (spec 005 FR-027): latency percentiles, fallback rate, unparseable-reply rate."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import Any


def percentile(values: Sequence[float], p: float) -> float | None:
    """Nearest-rank percentile, p in (0, 100]."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def step_percentiles(records: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, float | None]]:
    per_step: dict[str, list[float]] = {}
    for r in records:
        for step, ms in (r.get("steps_ms") or {}).items():
            per_step.setdefault(step, []).append(float(ms) / 1000)
    return {
        step: {"p50": percentile(v, 50), "p95": percentile(v, 95)} for step, v in per_step.items()
    }


def fallback_rate(audit_rows: Iterable[Mapping[str, Any]]) -> float | None:
    rows = list(audit_rows)
    if not rows:
        return None
    return sum(1 for r in rows if r.get("fallback")) / len(rows)


def unparseable_rate(events: Counter[str], audit_rows: Iterable[Mapping[str, Any]]) -> float | None:
    """Unparseable model replies per model call. A call is one entry in an audit record's models."""
    calls = sum(len(r.get("models") or []) for r in audit_rows)
    if calls == 0:
        return None
    return events["model_unparseable"] / calls
