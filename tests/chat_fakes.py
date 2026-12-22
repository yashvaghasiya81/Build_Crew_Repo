"""Test doubles for the spec 003 chat pipeline, shared by unit, integration and security tests.

None of them calls a language model. `FakeAnswerStep` imitates a well-behaved answer model:
it cites only the given chunks that share a content word with the question, and returns
None (no citation, so "couldn't find") when none does.
"""

import hashlib
import math
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from rag.access import User
from rag.shared import (
    AnswerDraft,
    AuditRecord,
    CatalogTable,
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
from rag.sql import QueryDraft

_WORD = re.compile(r"[a-z0-9][a-z0-9-]*")
_STOP = {
    "what",
    "which",
    "when",
    "where",
    "does",
    "about",
    "with",
    "from",
    "that",
    "this",
    "have",
    "your",
    "there",
    "their",
    "tell",
    "much",
    "many",
    "show",
    "give",
    "please",
    "our",
    "the",
}


def content_words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) >= 4 and w not in _STOP}


class BagOfWordsEmbedder:
    """`Embedder` whose vectors are hashed bags of words: texts that share words are close.

    Deterministic and model-free, so semantic-search tests can reason about which chunks
    are nearest to a question.
    """

    def __init__(self, dim: int = 384, max_tokens: int = 510) -> None:
        self.dim = dim
        self.max_tokens = max_tokens

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]

    def token_offsets(self, text: str) -> list[tuple[int, int]]:
        return [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        words = _WORD.findall(text.lower()) or ["<empty>"]
        for word in words:
            digest = hashlib.sha256(word.encode()).digest()
            vec[int.from_bytes(digest[:4], "big") % self.dim] += 1.0
        norm = math.sqrt(sum(x * x for x in vec)) or 1.0
        return [x / norm for x in vec]


def make_user(user_id: uuid.UUID, groups: Sequence[uuid.UUID] = (), email: str = "") -> User:
    return User(
        id=user_id, email=email or f"{user_id}@example.com", groups=frozenset(groups), acl_version=0
    )


@dataclass
class CallLog:
    """Shared, ordered record of which pipeline steps ran."""

    calls: list[str] = field(default_factory=list)


@dataclass
class FakeInputGuard:
    log: CallLog = field(default_factory=CallLog)
    refuse: bool = False

    def check_input(self, question: str) -> InputVerdict:
        self.log.calls.append("input")
        return InputVerdict(allowed=not self.refuse, actions={"injection": self.refuse})


@dataclass
class FakeIntentStep:
    log: CallLog = field(default_factory=CallLog)
    result: IntentResult = field(
        default_factory=lambda: IntentResult("vector", 0.9, models=("fake/intent",))
    )
    seen_history: list[Sequence[Turn]] = field(default_factory=list)

    def route(self, question: str, history: Sequence[Turn]) -> IntentResult:
        self.log.calls.append("intent")
        self.seen_history.append(list(history))
        return self.result


@dataclass
class FakeRetrieveStep:
    log: CallLog = field(default_factory=CallLog)
    chunks: Sequence[RetrievedChunk] = ()
    error: Exception | None = None
    documents: Sequence[VisibleDocument] = ()
    queries: list[str] = field(default_factory=list)

    def retrieve(self, question: str, user: User) -> list[RetrievedChunk]:
        self.log.calls.append("retrieve")
        self.queries.append(question)
        if self.error is not None:
            raise self.error
        return list(self.chunks)

    def list_documents(self, user: User) -> list[VisibleDocument]:
        self.log.calls.append("list_documents")
        return list(self.documents)

    def profile(self, user: User) -> tuple[str | None, list[str]]:
        self.log.calls.append("profile")
        return "Cubegle", ["HR"]

    def document_chunks(
        self, user: User, document_ids: Sequence[uuid.UUID], per_document: int = 2
    ) -> list[RetrievedChunk]:
        self.log.calls.append("document_chunks")
        wanted = set(document_ids)
        return [c for c in self.chunks if c.document_id in wanted]


@dataclass
class FakeAnswerStep:
    """Cites the chunks that share a content word with the question (at most 3)."""

    log: CallLog = field(default_factory=CallLog)
    excerpt_chars: int = 240
    error: Exception | None = None
    seen_chunks: list[list[RetrievedChunk]] = field(default_factory=list)
    seen_data: list[QueryResult | None] = field(default_factory=list)

    def answer(
        self,
        question: str,
        chunks: Sequence[RetrievedChunk],
        history: Sequence[Turn],
        data: QueryResult | None = None,
        cover_all: bool = False,
    ) -> AnswerDraft | None:
        """Rows, when given, are echoed in full and cited as their table (spec 004)."""
        self.log.calls.append("answer")
        self.seen_chunks.append(list(chunks))
        self.seen_data.append(data)
        if self.error is not None:
            raise self.error
        words = content_words(question)
        cited = [c for c in chunks if words & content_words(c.text)][:3]
        parts = [c.text for c in cited]
        citations = [
            Citation(c.document_title, c.text[: self.excerpt_chars], c.chunk_id, c.document_id)
            for c in cited
        ]
        if data is not None and not data.is_empty:
            parts.append("; ".join(" ".join(str(v) for v in row) for row in data.rows))
            citations += [
                Citation(title, "", kind="table") for title in (data.sources or data.tables)
            ]
        if not citations:
            return None
        return AnswerDraft(
            text=" ".join(parts), citations=tuple(citations), models=("fake/answer",)
        )


@dataclass
class FakeDataStep:
    """The data route (spec 004) with a scripted outcome; empty by default."""

    log: CallLog = field(default_factory=CallLog)
    outcome: DataOutcome = field(
        default_factory=lambda: DataOutcome("empty", None, "SELECT 1 LIMIT 100")
    )
    error: Exception | None = None

    def run(self, question: str, user: User, history: Sequence[Turn]) -> DataOutcome:
        self.log.calls.append("data")
        if self.error is not None:
            raise self.error
        return self.outcome


@dataclass
class FakeQueryWriter:
    """Stands in for the ADK SQL agent (task `sql`): returns scripted SQL per question,
    and records what it was shown so tests can check no row value reached it."""

    sql_by_question: Mapping[str, str] = field(default_factory=dict)
    default_sql: str = "SELECT 1"
    seen: list[tuple[str, list[CatalogTable]]] = field(default_factory=list)

    def write(
        self, question: str, catalog: Sequence[CatalogTable], history: Sequence[Turn]
    ) -> QueryDraft:
        self.seen.append((question, list(catalog)))
        return QueryDraft(self.sql_by_question.get(question, self.default_sql), ("fake/sql",))


@dataclass
class FakeOutputGuard:
    """Pass-through output check that records what it saw; can withhold or fail."""

    log: CallLog = field(default_factory=CallLog)
    withhold: bool = False
    error: Exception | None = None
    seen: list[dict[str, str]] = field(default_factory=list)
    transform: Callable[[str], str] = field(default=lambda s: s)

    def check_output(self, texts: Mapping[str, str], requester: User) -> OutputVerdict:
        self.log.calls.append("output")
        self.seen.append(dict(texts))
        if self.error is not None:
            raise self.error
        if self.withhold:
            return OutputVerdict(texts=None, withheld=True, actions={"blocked": ["SECRETS"]})
        return OutputVerdict(texts={k: self.transform(v) for k, v in texts.items()})


@dataclass
class FakeConversationStore:
    turns: dict[tuple[uuid.UUID, uuid.UUID], list[Turn]] = field(default_factory=dict)

    def load(self, user_id: uuid.UUID, session_id: uuid.UUID) -> list[Turn]:
        return list(self.turns.get((user_id, session_id), []))

    def append(self, user_id: uuid.UUID, session_id: uuid.UUID, turn: Turn) -> None:
        self.turns.setdefault((user_id, session_id), []).append(turn)


@dataclass
class AuditSink:
    """Audit writer that keeps records in memory instead of writing to the database."""

    records: list[AuditRecord] = field(default_factory=list)

    def __call__(self, record: AuditRecord) -> None:
        self.records.append(record)


def chunk(text: str, title: str = "Doc", rank: int = 0) -> RetrievedChunk:
    return RetrievedChunk(uuid.uuid4(), uuid.uuid4(), title, 0, text, rank)


def fake_steps(**overrides: Any) -> dict[str, Any]:
    """A full set of fake steps sharing one `CallLog`, for `ChatAssistant(**steps)`."""
    log = overrides.pop("log", CallLog())
    steps: dict[str, Any] = {
        "input_guard": FakeInputGuard(log),
        "intent": FakeIntentStep(log),
        "retriever": FakeRetrieveStep(log),
        "answerer": FakeAnswerStep(log),
        "output_guard": FakeOutputGuard(log),
        "data_route": FakeDataStep(log),
        "audit": AuditSink(),
    }
    steps.update(overrides)
    return steps


@dataclass
class ModelCall:
    task: str
    instruction: str
    user_content: str


@dataclass
class FakeModelClient:
    """`ModelClient` returning scripted JSON per task; records every call it receives."""

    replies: dict[str, str] = field(default_factory=dict)
    calls: list[ModelCall] = field(default_factory=list)

    def complete(self, task: str, instruction: str, user_content: str, schema: Any) -> Any:
        from rag.shared import ModelReply

        self.calls.append(ModelCall(task, instruction, user_content))
        return ModelReply(text=self.replies.get(task, "{}"), model=f"fake/{task}")
