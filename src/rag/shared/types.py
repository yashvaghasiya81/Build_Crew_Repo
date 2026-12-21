"""Value types the spec 003 layers exchange (retrieval, routing, generation, guardrail,
assistant).

They live in `shared/` because those modules may not import each other (CLAUDE.md module
convention): generation needs the retrieved-chunk type and the assistant needs every
step's result type, and only `shared/` may be imported by all of them.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

# `catalog` (spec 013): the user asks which documents they may see, not what one says.
# `overview` (spec 013): the user asks about a whole area of documents ("HR policies").
IntentLabel = Literal["vector", "sql", "both", "unclear", "catalog", "overview"]


@dataclass(frozen=True)
class RetrievedChunk:
    """A chunk the requesting user may see, with its rank in the final retrieval order."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    document_title: str
    ordinal: int
    text: str
    rank: int = 0


@dataclass(frozen=True)
class VisibleDocument:
    """One document the requesting user may see (spec 013): metadata only, no text."""

    source: str
    source_id: str
    title: str
    document_id: uuid.UUID | None = None


CitationKind = Literal["document", "table"]


@dataclass(frozen=True)
class Citation:
    """What the user is shown for one cited source.

    A document citation names a chunk's document and an excerpt cut from stored text. A
    table citation (spec 004) names a catalog table by its description and carries no row
    values: its excerpt is empty and it has no chunk or document id.
    """

    document_title: str
    excerpt: str
    chunk_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    kind: CitationKind = "document"


@dataclass(frozen=True)
class Turn:
    """One earlier question and the answer that was returned (both already guarded)."""

    question: str
    answer: str


@dataclass(frozen=True)
class IntentResult:
    label: IntentLabel
    confidence: float
    follow_up: str | None = None
    models: tuple[str, ...] = ()


@dataclass(frozen=True)
class AnswerDraft:
    """A generated answer whose citations all point to chunks retrieved for this request."""

    text: str
    citations: tuple[Citation, ...]
    models: tuple[str, ...] = ()


@dataclass(frozen=True)
class InputVerdict:
    allowed: bool
    actions: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class OutputVerdict:
    """`texts` holds the guarded texts under the same keys; it is None when withheld."""

    texts: Mapping[str, str] | None
    withheld: bool = False
    actions: Mapping[str, Any] = field(default_factory=dict)


# --- Spec 004: the SQL route ---------------------------------------------------------


@dataclass(frozen=True)
class CatalogTable:
    """One `table_catalog` entry as the SQL agent sees it: never any row values."""

    name: str
    description: str
    columns: tuple[str, ...] = ()


@dataclass(frozen=True)
class ValidQuery:
    """A query that passed every check, re-rendered with its LIMIT forced.

    Only `rag.sql.validate()` builds one in product code; `sql` is the only text run.
    """

    sql: str
    tables: tuple[str, ...] = ()


@dataclass(frozen=True)
class QueryResult:
    """The rows a valid query returned for the requesting user (at most max_rows)."""

    sql: str
    tables: tuple[str, ...]
    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    # The catalog descriptions of `tables`, for table citations (never row values).
    sources: tuple[str, ...] = ()

    @property
    def row_count(self) -> int:
        return len(self.rows)

    @property
    def is_empty(self) -> bool:
        """No rows, or only rows whose every value is NULL (e.g. SUM over no rows)."""
        return all(all(v is None for v in row) for row in self.rows)


DataOutcomeKind = Literal["rows", "empty", "rejected"]


@dataclass(frozen=True)
class DataOutcome:
    """How the data route ended for one question. Internal failures raise instead."""

    kind: DataOutcomeKind
    result: QueryResult | None
    sql_text: str
    reject_reason: str | None = None
    models: tuple[str, ...] = ()
