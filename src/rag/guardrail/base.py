"""Guardrail contracts: injection detectors for input, a scanner for output."""

from dataclasses import dataclass
from typing import Protocol


class InjectionDetector(Protocol):
    def is_injection(self, text: str) -> bool: ...


@dataclass(frozen=True)
class Finding:
    """One sensitive span found in a text: `text[start:end]` is of `entity_type`."""

    entity_type: str
    start: int
    end: int
    score: float = 1.0


class OutputScanner(Protocol):
    def scan(self, text: str, entities: frozenset[str]) -> list[Finding]: ...
