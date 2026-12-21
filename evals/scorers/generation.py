"""Generation scorers, exact part (spec 005 FR-022). Judge scores live in evals/judge.py."""

from __future__ import annotations

from collections.abc import Iterable


def must_contain_pass(answer: str, phrases: Iterable[str]) -> bool | None:
    """Every phrase appears in the answer, case-insensitively. None when no phrases are listed."""
    wanted = [p for p in phrases]
    if not wanted:
        return None
    lowered = answer.casefold()
    return all(p.casefold() in lowered for p in wanted)
