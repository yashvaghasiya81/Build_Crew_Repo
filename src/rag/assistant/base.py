"""Contracts of the chat assistant: its result, and the steps it calls in a fixed order.

Each step is a Protocol so the assistant can be built from the real modules (guardrail,
routing, retrieval, generation, sql) or from test fakes. Only the assistant combines them.
"""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from rag.access import User
from rag.shared import (
    AnswerDraft,
    AuditRecord,
    Citation,
    DataOutcome,
    InputVerdict,
    IntentResult,
    OutputVerdict,
    QueryResult,
    RetrievedChunk,
    Turn,
    VisibleDocument,
)

ResponseKind = Literal["answer", "follow_up", "no_answer", "refused", "withheld"]
RouteTaken = Literal["vector", "sql", "both", "unclear", "refused", "catalog", "overview"]


@dataclass(frozen=True)
class ChatResult:
    """What `/chat` returns for one question (spec 003 FR-001)."""

    kind: ResponseKind
    answer: str
    citations: tuple[Citation, ...]
    route: RouteTaken
    follow_up: bool = False
    note: str | None = None


class ChatFailed(RuntimeError):
    """An internal step failed; the API answers with the one generic error (FR-006)."""


class ChatBusy(ChatFailed):
    """Every free model is at its limit; the API asks the user to try again (spec 021 FR-006)."""


class InputGuard(Protocol):
    def check_input(self, question: str) -> InputVerdict: ...


class IntentStep(Protocol):
    def route(self, question: str, history: Sequence[Turn]) -> IntentResult: ...


class RetrieveStep(Protocol):
    def retrieve(self, question: str, user: User) -> list[RetrievedChunk]: ...

    def list_documents(self, user: User) -> list[VisibleDocument]:
        """Every document `user` may see, metadata only (spec 013 FR-002)."""
        ...

    def profile(self, user: User) -> tuple[str | None, list[str]]:
        """The user's company name and group names (spec 013 FR-012)."""
        ...

    def document_chunks(
        self, user: User, document_ids: Sequence[uuid.UUID], per_document: int = 2
    ) -> list[RetrievedChunk]:
        """The opening chunks of the given documents `user` may see (spec 013 overview)."""
        ...


class DataStep(Protocol):
    """The SQL route (spec 004): write, validate and run one query for `user`.

    Returns how it ended (rows, empty, rejected); internal failures raise."""

    def run(self, question: str, user: User, history: Sequence[Turn]) -> DataOutcome: ...


class AnswerStep(Protocol):
    def answer(
        self,
        question: str,
        chunks: Sequence[RetrievedChunk],
        history: Sequence[Turn],
        data: QueryResult | None = None,
        cover_all: bool = False,
    ) -> AnswerDraft | None:
        """None when no valid citation remains (003 FR-028). `data` holds the user's rows
        on the `sql` and `both` routes (spec 004), passed as quoted data only."""
        ...


class OutputGuard(Protocol):
    def check_output(self, texts: Mapping[str, str], requester: User) -> OutputVerdict: ...


class ConversationStore(Protocol):
    def load(self, user_id: uuid.UUID, session_id: uuid.UUID) -> list[Turn]: ...

    def append(self, user_id: uuid.UUID, session_id: uuid.UUID, turn: Turn) -> None: ...


class AuditWriter(Protocol):
    def __call__(self, record: AuditRecord) -> None: ...
