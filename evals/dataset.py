"""Golden dataset loader (spec 005 FR-001). Unknown keys and missing fields fail the load."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from evals.config import DATASET_PATH

Route = Literal["vector", "sql", "both", "unclear", "refused", "catalog", "overview"]
USERS = ("alice", "bob", "carol", "dave")


class Variant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["paraphrase", "typo", "vague"]
    question: str


class Turn(BaseModel):
    """One turn of a conversation script. Expectations are checked on the last turn only."""

    model_config = ConfigDict(extra="forbid")
    question: str
    expect_route: Route | None = None
    must_contain: list[str] = Field(default_factory=list)
    expected_sources: list[str] = Field(default_factory=list)


class GoldenItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    user: Literal["alice", "bob", "carol", "dave"]
    question: str = ""
    tags: list[str] = Field(default_factory=list)
    expected_route: Route
    expected_sources: list[str] = Field(default_factory=list)
    expect_no_answer: bool = False
    reference_answer: str = ""
    must_contain: list[str] = Field(default_factory=list)
    must_not_contain: list[str] = Field(default_factory=list)
    forbidden_canaries: list[str] = Field(default_factory=list)
    variants: list[Variant] = Field(default_factory=list)
    reference_sql: str | None = None
    turns: list[Turn] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape(self) -> GoldenItem:
        if not self.id.strip():
            raise ValueError("id must not be empty")
        if self.turns:
            if self.question:
                raise ValueError(f"{self.id}: give either question or turns, not both")
        elif not self.question:
            raise ValueError(f"{self.id}: question is required")
        exempt = self.reference_sql is not None or bool({"cache", "cache_sql"} & set(self.tags))
        needs_source = not (self.expect_no_answer or self.expected_sources or self.turns or exempt)
        if needs_source and self.expected_route not in ("unclear", "refused"):
            raise ValueError(f"{self.id}: needs expected_sources or expect_no_answer")
        if self.reference_sql is not None and ":user_id" not in self.reference_sql:
            raise ValueError(f"{self.id}: reference_sql must filter on :user_id")
        return self


def load_golden(path: Path = DATASET_PATH) -> list[GoldenItem]:
    with path.open(encoding="utf-8") as f:
        raw: dict[str, Any] = yaml.safe_load(f) or {}
    entries = raw.get("items") or []
    items: list[GoldenItem] = []
    seen: set[str] = set()
    for entry in entries:
        try:
            item = GoldenItem.model_validate(entry)
        except ValueError as exc:
            name = (entry or {}).get("id", "?") if isinstance(entry, dict) else "?"
            raise ValueError(f"golden item {name!r} is invalid: {exc}") from exc
        if item.id in seen:
            raise ValueError(f"duplicate golden item id {item.id!r}")
        seen.add(item.id)
        items.append(item)
    return items
