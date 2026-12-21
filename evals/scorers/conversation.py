"""Conversation and robustness scorers (spec 005 FR-024, FR-025)."""

from __future__ import annotations

from collections.abc import Iterable


def follow_up_resolution(script_passes: Iterable[bool | None]) -> float | None:
    """Share of multi-turn scripts whose final turn met its expectation."""
    scored = [p for p in script_passes if p is not None]
    if not scored:
        return None
    return sum(1 for p in scored if p) / len(scored)


def robustness_drop(original: float | None, variant: float | None) -> float | None:
    """Score drop from the original question to its variants (positive = worse on variants)."""
    if original is None or variant is None:
        return None
    return original - variant
