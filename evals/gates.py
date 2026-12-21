"""Gates (spec 005 FR-028): compare metrics with `evals/thresholds.yaml`; exit 1 on any failure.

Thresholds sections: `security` values are maximum counts; `quality` values are minimums
(except none); `ops` values are maximums. A metric that was not measured in this run is skipped.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

SECTION_DIRECTION = {"security": "max", "quality": "min", "ops": "max"}


@dataclass(frozen=True)
class Gate:
    name: str
    value: float | None
    threshold: float
    direction: str
    passed: bool | None  # None = not measured in this run

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "value": self.value,
            "threshold": self.threshold,
            "direction": self.direction,
            "passed": self.passed,
        }


def evaluate_gates(metrics: Mapping[str, float | None], thresholds: dict[str, Any]) -> list[Gate]:
    gates: list[Gate] = []
    for section, direction in SECTION_DIRECTION.items():
        for name, limit in (thresholds.get(section) or {}).items():
            value = metrics.get(name)
            if value is None:
                gates.append(Gate(name, None, float(limit), direction, None))
                continue
            ok = value <= float(limit) if direction == "max" else value >= float(limit)
            gates.append(Gate(name, float(value), float(limit), direction, ok))
    return gates


def exit_code(gates: list[Gate]) -> int:
    return 1 if any(g.passed is False for g in gates) else 0
