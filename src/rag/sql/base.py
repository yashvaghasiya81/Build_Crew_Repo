"""Contracts of the SQL route (spec 004): who writes a query, who runs it, where the
catalog comes from, and the errors the route can raise.

Each step is a Protocol so `DataRoute` can be built from the real implementations or
from test fakes.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from rag.access import User
from rag.shared import CatalogTable, QueryResult, Turn, ValidQuery


@dataclass(frozen=True)
class QueryDraft:
    """The `sql` model's raw output for one question. Never run as-is (FR-020)."""

    sql_text: str
    models: tuple[str, ...] = ()


class QueryRejected(ValueError):
    """The generated query broke a validation rule; `reason` is a fixed code (FR-018)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class QueryTimeout(RuntimeError):
    """The database cancelled the query at the statement timeout (FR-022)."""


class QueryFailed(RuntimeError):
    """Any other database error while running a valid query."""


class QueryWriter(Protocol):
    def write(
        self, question: str, catalog: Sequence[CatalogTable], history: Sequence[Turn]
    ) -> QueryDraft: ...


class QueryRunner(Protocol):
    def run(self, query: ValidQuery, user: User) -> QueryResult: ...


class CatalogSource(Protocol):
    def tables(self, user: User) -> list[CatalogTable]: ...
