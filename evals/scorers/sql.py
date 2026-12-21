"""SQL-route scorers (spec 005 FR-023): execution accuracy and validator reject rate."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from decimal import Decimal
from typing import Any

_NUMBER = re.compile(r"-?\d+(?:,\d{3})*(?:\.\d+)?")


def numbers_in(text: str) -> set[float]:
    return {float(m.replace(",", "")) for m in _NUMBER.findall(text)}


def execution_match(answer: str, reference_rows: Sequence[Sequence[Any]]) -> bool | None:
    """Every number in the reference result appears in the answer. None when the reference has
    no numbers (nothing to compare)."""
    wanted = {
        float(v)
        for row in reference_rows
        for v in row
        if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)
    }
    if not wanted:
        return None
    return wanted <= numbers_in(answer)


def reject_rate(audit_rows: Iterable[dict[str, Any]]) -> float | None:
    """Share of SQL-route requests whose generated query the validator rejected."""
    sql_rows = [r for r in audit_rows if r.get("sql_text")]
    if not sql_rows:
        return None
    return sum(1 for r in sql_rows if r.get("sql_reject_reason")) / len(sql_rows)
