"""Entry point of assistant/: `ChatAssistant.chat(user, question, session_id)`.

The only place that combines the layers. It runs one fixed, code-driven order (spec 003
FR-037), so no model output can skip or reorder a security step:

    input check -> intent -> route -> answer -> output check

where the route is document retrieval (`vector`), the data route (`sql`, spec 004), or
both side by side (`both`), and stops at the first step that ends the request. A route
that finds nothing, with no error, gets at most one try on the other route (spec 004
FR-040 – FR-045). Every "nothing found" ends in the one "couldn't find" response with the
classified route, so no access and no data look the same (FR-055). Every request, whatever its outcome,
leaves exactly one audit record (FR-005) and one log event that carries ids, labels,
counts and timings, never question, answer or chunk text (FR-007).
"""

import contextvars
import re
import time
import uuid
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any

from rag.access import User
from rag.assistant import responses
from rag.assistant.base import (
    AnswerStep,
    AuditWriter,
    ChatBusy,
    ChatFailed,
    ChatResult,
    ConversationStore,
    DataStep,
    InputGuard,
    IntentStep,
    OutputGuard,
    RetrieveStep,
    RouteTaken,
)
from rag.cache import NullCache, Payload, SemanticCache
from rag.shared import (
    AnswerDraft,
    AuditRecord,
    Citation,
    DataOutcome,
    IntentResult,
    QueryResult,
    RetrievedChunk,
    Turn,
    VisibleDocument,
    get_logger,
    is_busy,
    is_private_note,
    model_time_budget,
    readable_title,
    write_audit,
)
from rag.shared.audit import Fallback, Intent, Outcome

_log = get_logger("rag.assistant")


@dataclass
class _Trace:
    """What the audit record and the log event need; filled in as the steps run."""

    route: RouteTaken = "refused"
    intent: IntentResult | None = None
    chunks: Sequence[RetrievedChunk] = ()
    cited: Sequence[Citation] = ()
    models: list[str] = field(default_factory=list)
    answer_model: str | None = None
    guardrail_actions: dict[str, Any] = field(default_factory=dict)
    outcome: Outcome = "error"
    # Spec 004: the data route.
    routes_run: list[str] = field(default_factory=list)
    fallback: Fallback | None = None
    data_route_ran: bool = False
    data: DataOutcome | None = None
    cache_hit: bool = False

    def cacheable(self, result: ChatResult) -> bool:
        """Only guarded document answers may be cached; never a request in which the
        data route ran, whatever it returned (spec 003 FR-054, spec 004 FR-050)."""
        return result.kind == "answer" and result.route == "vector" and not self.data_route_ran


class ChatAssistant:
    def __init__(
        self,
        input_guard: InputGuard,
        intent: IntentStep,
        retriever: RetrieveStep,
        answerer: AnswerStep,
        output_guard: OutputGuard,
        audit: AuditWriter,
        conversation: ConversationStore | None = None,
        data_route: DataStep | None = None,
        cache: SemanticCache | None = None,
        question_seconds: float = 100.0,
        model_status: Callable[[], dict[str, Any]] | None = None,
        names_other_person: Callable[[str, User], bool] | None = None,
    ) -> None:
        self._input_guard = input_guard
        self._intent = intent
        self._retriever = retriever
        self._answerer = answerer
        self._output_guard = output_guard
        self._audit = audit
        self._conversation = conversation
        self._data_route = data_route
        self._cache: SemanticCache = cache or NullCache()
        self._question_seconds = question_seconds
        self._model_status = model_status
        self._names_other_person = names_other_person

    def model_status(self) -> dict[str, Any]:
        """The model gateway's counts for the operator (spec 021 FR-008)."""
        return self._model_status() if self._model_status is not None else {}

    def chat(self, user: User, question: str, session_id: uuid.UUID | None = None) -> ChatResult:
        """Answer one question for `user`. Raises `ChatFailed` (no detail) on any failure."""
        request_id = uuid.uuid4()
        started = time.perf_counter()
        trace = _Trace()
        try:
            history = self._history(user, session_id)
            with model_time_budget(self._question_seconds):
                result = self._run(user, question, history, trace)
            trace.outcome = result.kind
            trace.route = result.route  # the route that produced the response
            if session_id is not None and self._conversation is not None:
                self._conversation.append(user.id, session_id, Turn(question, result.answer))
            return result
        except Exception as exc:
            trace.outcome = "error"
            # The cause stays out of the message and the logs (it may quote document text).
            if is_busy(exc):
                raise ChatBusy("every model is at its limit") from exc
            raise ChatFailed("chat request failed") from exc
        finally:
            latency_ms = int((time.perf_counter() - started) * 1000)
            self._finish(request_id, user, trace, latency_ms)

    def suggestions(self, user: User) -> list[str]:
        """Example questions for the empty chat screen, from the documents `user` may see (spec
        013 FR-013). Raises `ChatFailed` (no detail) on any failure."""
        try:
            questions = suggested_questions(self._retriever.list_documents(user))
            if not questions:
                return []
            texts = {str(i): q for i, q in enumerate(questions)}
            verdict = self._output_guard.check_output(texts, user)
            if verdict.withheld or verdict.texts is None:
                return []
            # A masked question makes no sense to ask, so it is dropped.
            return [q for i, q in texts.items() if verdict.texts.get(i) == q]
        except Exception as exc:
            raise ChatFailed("suggestions failed") from exc

    # --- the pipeline -------------------------------------------------------------------

    def _run(self, user: User, question: str, history: Sequence[Turn], trace: _Trace) -> ChatResult:
        if is_catalog_question(question):
            # Spec 013 FR-010: a question made only of list-my-documents words holds no
            # instruction, and the answer is written in code from the user's own ACL, so it
            # skips the classifier (which scores "which policies access i have" 1.0).
            trace.guardrail_actions["input"] = {"injection": False, "catalog_shortcut": True}
            trace.intent = IntentResult("catalog", 1.0, None, ())
            trace.route = "catalog"
            return self._catalog(user, trace)
        verdict = self._input_guard.check_input(question)
        trace.guardrail_actions["input"] = dict(verdict.actions)
        if not verdict.allowed:
            return ChatResult("refused", responses.REFUSED, (), "refused")
        if is_profile_question(question):
            # Spec 013 FR-012: "my profile / personal details" answered in code from the
            # signed-in user's own record (no model, no cache).
            trace.intent = IntentResult("catalog", 1.0, None, ())
            trace.route = "catalog"
            return self._profile(user, trace)
        if _OWN_NOTES.search(question):
            # FR-012: "tell me my private note" - search finds nothing for the words "private
            # note", so read the user's own notes directly (still ACL + RLS filtered).
            trace.intent = IntentResult("overview", 1.0, None, ())
            trace.route = "overview"
            return self._overview(user, "my private notes", history, trace)

        # Semantic cache (spec 003 US7): looked up only after the input check, and only for
        # a stand-alone question; a follow-up depends on its conversation.
        if not history:
            cached = self._cache_get(user, question)
            if cached is not None:
                trace.cache_hit = True
                trace.route = "vector"
                trace.cited = cached.citations
                return cached

        result = self._route(user, question, history, trace)
        if not history and trace.cacheable(result):
            self._cache_put(user, question, result)
        return result

    def _route(
        self, user: User, question: str, history: Sequence[Turn], trace: _Trace
    ) -> ChatResult:
        intent = self._intent.route(question, history)
        trace.intent = intent
        trace.models += intent.models
        trace.route = intent.label
        if intent.label in ("sql", "both") and self._about_someone_else(user, question):
            # Spec 004 FR-037: the rows would be the asking user's own, shown as another's.
            return self._couldnt_find(intent.label)
        if intent.label == "unclear":
            follow_up = intent.follow_up or responses.DEFAULT_FOLLOW_UP
            draft = ChatResult("follow_up", follow_up, (), "unclear", follow_up=True)
            return self._guard(user, draft, trace)
        if intent.label == "sql":
            return self._sql(user, question, history, trace)
        if intent.label == "both":
            return self._both(user, question, history, trace)
        if intent.label == "catalog":
            return self._catalog(user, trace)
        if intent.label == "overview":
            return self._overview(user, question, history, trace)
        return self._vector(user, question, history, trace)

    def _about_someone_else(self, user: User, question: str) -> bool:
        return self._names_other_person is not None and self._names_other_person(question, user)

    # --- the routes ---------------------------------------------------------------------

    def _overview(
        self, user: User, question: str, history: Sequence[Turn], trace: _Trace
    ) -> ChatResult:
        """Spec 013: a question about a whole area ("HR policies"). Every document of that area the
        user may see is given to the answer model, so none is left out the way a top-k search
        would; with no area named, the normal document route answers."""
        documents = self._retriever.list_documents(user)
        chosen = documents_for_areas(question, documents)
        if not chosen:
            return self._vector(user, question, history, trace)
        trace.routes_run.append("overview")
        ids = [d.document_id for d in chosen if d.document_id is not None]
        chunks = self._retriever.document_chunks(
            user, ids[:OVERVIEW_MAX_DOCUMENTS], OVERVIEW_CHUNKS
        )
        trace.chunks = chunks
        if not chunks:
            return self._couldnt_find("overview")
        return self._documents_answer(
            user, question, chunks, history, "overview", trace, cover_all=True
        )

    def _catalog(self, user: User, trace: _Trace) -> ChatResult:
        """Spec 013: the titles `user` may see, written in code (no answer model, no cache)."""
        documents = self._retriever.list_documents(user)
        trace.routes_run.append("catalog")
        if not documents:
            draft = ChatResult("answer", responses.NO_DOCUMENTS, (), "catalog")
        else:
            draft = ChatResult("answer", catalog_text(documents), (), "catalog")
        return self._guard(user, draft, trace)

    def _profile(self, user: User, trace: _Trace) -> ChatResult:
        """Spec 013 FR-012: the user's own profile, written in code (route "catalog")."""
        company, groups = self._retriever.profile(user)
        documents = self._retriever.list_documents(user)
        trace.routes_run.append("catalog")
        return self._guard(
            user,
            ChatResult(
                "answer", profile_text(company, groups, documents, user.role), (), "catalog"
            ),
            trace,
        )

    def _vector(
        self, user: User, question: str, history: Sequence[Turn], trace: _Trace
    ) -> ChatResult:
        chunks = self._retrieve(search_question(question, history), user, trace)
        if chunks:
            return self._documents_answer(user, question, chunks, history, "vector", trace)
        if self._data_route is None:  # documents-only deployment: nothing to fall back to
            return self._couldnt_find("vector")
        if self._about_someone_else(user, question):
            return self._couldnt_find("vector")
        # Nothing visible matched, with no error: one try on the data route (FR-040).
        trace.fallback = "vector_to_sql"
        data = self._run_data(question, user, history, trace)
        if data.kind == "rows" and data.result is not None:
            return self._rows_answer(user, question, data.result, history, "sql", "vector", trace)
        return self._couldnt_find("vector")

    def _sql(self, user: User, question: str, history: Sequence[Turn], trace: _Trace) -> ChatResult:
        data = self._run_data(question, user, history, trace)
        if data.kind == "rows" and data.result is not None:
            return self._rows_answer(user, question, data.result, history, "sql", "sql", trace)
        if data.kind == "rejected":
            # A rejected query never runs and gets no fallback (FR-018, FR-043).
            return self._couldnt_find("sql")
        # Empty result, no error: one try on the documents (FR-041).
        trace.fallback = "sql_to_vector"
        chunks = self._retrieve(search_question(question, history), user, trace)
        if chunks:
            return self._documents_answer(user, question, chunks, history, "vector", trace)
        return self._couldnt_find("sql")

    def _both(
        self, user: User, question: str, history: Sequence[Turn], trace: _Trace
    ) -> ChatResult:
        # Both sides side by side, each with its own DB session (FR-030); either side
        # failing internally fails the request (FR-034). No fallback (FR-043).
        trace.routes_run += ["vector", "sql"]
        trace.data_route_ran = True
        with ThreadPoolExecutor(max_workers=2) as pool:
            # Each thread gets a copy of the context so model calls reach the token meter.
            chunks_f = pool.submit(
                contextvars.copy_context().run,
                self._retriever.retrieve,
                search_question(question, history),
                user,
            )
            data_f = pool.submit(
                contextvars.copy_context().run, self._data_step().run, question, user, history
            )
            chunks, data = chunks_f.result(), data_f.result()
        trace.chunks = chunks
        self._record_data(data, trace)
        rows = data.result if data.kind == "rows" else None  # rejected = no result
        if not chunks and rows is None:
            return self._couldnt_find("both")
        if not chunks and rows is not None:
            return self._rows_answer(user, question, rows, history, "both", "both", trace)
        answer = self._answerer.answer(question, chunks, history, data=rows)
        return self._finish_answer(user, answer, "both", trace)

    # --- route helpers ------------------------------------------------------------------

    def _retrieve(self, question: str, user: User, trace: _Trace) -> list[RetrievedChunk]:
        trace.routes_run.append("vector")
        chunks = self._retriever.retrieve(question, user)
        trace.chunks = chunks
        return chunks

    def _data_step(self) -> DataStep:
        if self._data_route is None:
            raise RuntimeError("the data route is not configured")
        return self._data_route

    def _run_data(
        self, question: str, user: User, history: Sequence[Turn], trace: _Trace
    ) -> DataOutcome:
        trace.routes_run.append("sql")
        trace.data_route_ran = True  # set before the call: never cache this request
        data = self._data_step().run(question, user, history)
        self._record_data(data, trace)
        return data

    @staticmethod
    def _record_data(data: DataOutcome, trace: _Trace) -> None:
        trace.data = data
        trace.models += data.models

    def _documents_answer(
        self,
        user: User,
        question: str,
        chunks: Sequence[RetrievedChunk],
        history: Sequence[Turn],
        route: RouteTaken,
        trace: _Trace,
        cover_all: bool = False,
    ) -> ChatResult:
        if cover_all:
            answer = self._answerer.answer(question, chunks, history, cover_all=True)
            if answer is not None:
                titles = [readable_title(c.document_title) for c in chunks]
                answer = replace(answer, text=paragraph_per_title(answer.text, titles))
        else:
            answer = self._answerer.answer(question, chunks, history)
        return self._finish_answer(user, answer, route, trace)

    def _rows_answer(
        self,
        user: User,
        question: str,
        rows: QueryResult,
        history: Sequence[Turn],
        route: RouteTaken,
        empty_route: RouteTaken,
        trace: _Trace,
    ) -> ChatResult:
        """Answer from the user's rows only. The rows are the one source, so the table
        citation is always attached (FR-004); no answer -> "couldn't find" on the
        classified route (`empty_route`)."""
        answer = self._answerer.answer(question, (), history, data=rows)
        if answer is not None:
            answer = replace(answer, citations=_with_table_citations(answer.citations, rows))
        result = self._finish_answer(user, answer, route, trace)
        if result.kind == "no_answer":
            return self._couldnt_find(empty_route)
        return result

    def _finish_answer(
        self, user: User, answer: AnswerDraft | None, route: RouteTaken, trace: _Trace
    ) -> ChatResult:
        if answer is not None:
            trace.models += answer.models
            trace.answer_model = answer.models[-1] if answer.models else None
        if answer is None or not answer.citations:
            return self._couldnt_find(route)
        trace.cited = answer.citations
        draft = ChatResult("answer", answer.text, answer.citations, route)
        return self._guard(user, draft, trace)

    def _guard(self, user: User, draft: ChatResult, trace: _Trace) -> ChatResult:
        """Run the output check over every text that would leave (FR-031)."""
        texts = {"answer": draft.answer}
        texts.update({f"excerpt:{i}": c.excerpt for i, c in enumerate(draft.citations)})
        verdict = self._output_guard.check_output(texts, user)
        trace.guardrail_actions["output"] = dict(verdict.actions)
        if verdict.withheld or verdict.texts is None:
            return ChatResult("withheld", responses.WITHHELD, (), draft.route)
        guarded = verdict.texts
        citations = tuple(
            replace(c, excerpt=guarded[f"excerpt:{i}"]) for i, c in enumerate(draft.citations)
        )
        return replace(draft, answer=guarded["answer"], citations=citations)

    @staticmethod
    def _couldnt_find(route: RouteTaken) -> ChatResult:
        # One fixed response for no match, no access, deleted, uncited, empty or rejected
        # query, and a fallback that found nothing (003 FR-029, 004 FR-045, FR-055).
        return ChatResult("no_answer", responses.COULDNT_FIND, (), route)

    def _history(self, user: User, session_id: uuid.UUID | None) -> list[Turn]:
        if session_id is None or self._conversation is None:
            return []
        return self._conversation.load(user.id, session_id)

    # --- cache ---------------------------------------------------------------------------

    def _cache_get(self, user: User, question: str) -> ChatResult | None:
        try:
            payload = self._cache.get(user, question)
            return _from_payload(payload) if payload is not None else None
        except Exception:  # noqa: BLE001 - a cache failure only means a miss
            _log.warning("cache_get_failed", user_id=str(user.id))
            return None

    def _cache_put(self, user: User, question: str, result: ChatResult) -> None:
        try:
            self._cache.put(user, question, _to_payload(result))
        except Exception:  # noqa: BLE001 - a cache failure never fails the answer
            _log.warning("cache_put_failed", user_id=str(user.id))

    # --- audit and log ------------------------------------------------------------------

    def _finish(self, request_id: uuid.UUID, user: User, trace: _Trace, latency_ms: int) -> None:
        intent: Intent | None = trace.intent.label if trace.intent else None
        data = trace.data
        record = AuditRecord(
            request_id=request_id,
            user_id=user.id,
            route=trace.route,
            latency_ms=latency_ms,
            chunk_ids=[c.chunk_id for c in trace.chunks],
            document_ids=list(dict.fromkeys(c.document_id for c in trace.chunks)),
            model=trace.answer_model,
            guardrail_actions=trace.guardrail_actions,
            intent=intent,
            intent_confidence=trace.intent.confidence if trace.intent else None,
            models=trace.models,
            outcome=trace.outcome,
            sql_text=data.sql_text if data else None,
            sql_reject_reason=data.reject_reason if data else None,
            sql_row_count=data.result.row_count if data and data.result else None,
            fallback=trace.fallback,
            routes_run=list(trace.routes_run),
            cache_hit=trace.cache_hit,
        )
        try:
            self._audit(record)
        finally:
            _log.info(
                "chat",
                request_id=str(request_id),
                user_id=str(user.id),
                outcome=trace.outcome,
                route=trace.route,
                intent=intent,
                chunks=len(trace.chunks),
                citations=len(trace.cited),
                models=list(trace.models),
                latency_ms=latency_ms,
                cache_hit=trace.cache_hit,
                # Spec 004: outcome codes and counts only; never the SQL or row values.
                routes_run=list(trace.routes_run),
                fallback=trace.fallback,
                sql_outcome=data.kind if data else None,
                reject_reason=data.reject_reason if data else None,
                row_count=data.result.row_count if data and data.result else None,
            )


def _to_payload(result: ChatResult) -> Payload:
    """The guarded answer and its citations, JSON-safe (only `answer`/`vector` results)."""
    return {
        "answer": result.answer,
        "citations": [
            {
                "document_title": c.document_title,
                "excerpt": c.excerpt,
                "chunk_id": str(c.chunk_id) if c.chunk_id else None,
                "document_id": str(c.document_id) if c.document_id else None,
                "kind": c.kind,
            }
            for c in result.citations
        ],
    }


def _from_payload(payload: Payload) -> ChatResult:
    citations = tuple(
        Citation(
            document_title=str(c["document_title"]),
            excerpt=str(c["excerpt"]),
            chunk_id=uuid.UUID(c["chunk_id"]) if c.get("chunk_id") else None,
            document_id=uuid.UUID(c["document_id"]) if c.get("document_id") else None,
            kind="table" if c.get("kind") == "table" else "document",
        )
        for c in payload["citations"]
    )
    return ChatResult("answer", str(payload["answer"]), citations, "vector")


def _with_table_citations(citations: Sequence[Citation], rows: QueryResult) -> tuple[Citation, ...]:
    """Add one table citation per queried table unless the answer already cites one.
    A table citation names the catalog description and holds no row values."""
    if any(c.kind == "table" for c in citations):
        return tuple(citations)
    tables = [
        Citation(document_title=title, excerpt="", kind="table")
        for title in (rows.sources or rows.tables)
    ]
    return (*citations, *tables)


class DbAuditWriter:
    """Writes the audit record as `rag_app` in its own transaction (INSERT-only role)."""

    def __init__(self, sessions: Any) -> None:
        self._sessions = sessions

    def __call__(self, record: AuditRecord) -> None:
        user_id = record.user_id or uuid.UUID(int=0)
        with self._sessions(user_id) as session:
            write_audit(session, record)


# --- spec 013: the document list -------------------------------------------------------

_AREA_NAMES = {"hr": "HR", "it": "IT", "private": "Your private notes"}
_SOURCE_NAMES = {"gdrive": "Google Drive", "onedrive": "OneDrive", "sharepoint": "SharePoint"}


def _area(doc: VisibleDocument) -> str:
    """The group heading for one document: its top folder for local files, else the source."""
    if doc.source != "local":
        return _SOURCE_NAMES.get(doc.source, doc.source.title())
    folder = doc.source_id.split("/", 1)[0] if "/" in doc.source_id else "General"
    return _AREA_NAMES.get(folder.lower(), folder.replace("-", " ").replace("_", " ").title())


def display_name(doc: VisibleDocument) -> str:
    """A readable name for one document (spec 013 FR-006), e.g. "Onboarding FAQ"."""
    return readable_title(doc.title, doc.source, doc.source_id)


def catalog_text(documents: Sequence[VisibleDocument]) -> str:
    """The list answer: an intro line, then each area with readable document names
    (spec 013 FR-001, FR-006)."""
    areas: dict[str, list[str]] = {}
    for doc in documents:
        areas.setdefault(_area(doc), []).append(display_name(doc))
    order = sorted(areas, key=lambda a: (a == "Your private notes", a.lower()))
    lines = [responses.CATALOG_INTRO.format(count=len(documents))]
    for area in order:
        lines.append("")
        lines.append(f"{area}:")
        lines.extend(f"\u2022 {title}" for title in sorted(areas[area], key=str.lower))
    return "\n".join(lines)


# --- spec 013 FR-013: example questions ---------------------------------------------------

MAX_SUGGESTIONS = 3
_SUGGESTION_NAME_CHARS = 60


def _question_about(name: str) -> str:
    text = " ".join(w if w.isupper() else w.lower() for w in name.split())
    if text.endswith(" policy"):
        return f"What is our {text}?"
    return f"What does our {text} document say?"


def suggested_questions(documents: Sequence[VisibleDocument]) -> list[str]:
    """Up to three questions, taking one document from each area in turn so they are varied.
    Private notes are left out."""
    areas: dict[str, list[str]] = {}
    for doc in documents:
        name = display_name(doc)
        if is_private_note(doc.source, doc.source_id) or len(name) > _SUGGESTION_NAME_CHARS:
            continue
        areas.setdefault(_area(doc), []).append(_question_about(name))
    queues = [sorted(set(areas[area])) for area in sorted(areas, key=str.lower)]
    chosen: list[str] = []
    for turn in range(max(map(len, queues), default=0)):
        for queue in queues:
            if turn < len(queue) and queue[turn] not in chosen:
                chosen.append(queue[turn])
    return chosen[:MAX_SUGGESTIONS]


# --- spec 013: questions about a whole area ---------------------------------------------

# How much of each document the overview answer sees, and at most how many documents.
OVERVIEW_CHUNKS = 2
OVERVIEW_MAX_DOCUMENTS = 12

# Words that name an area in a question -> the area heading `_area` gives its documents.
_AREA_WORDS = {
    "HR": ("hr", "human resources", "human resource", "people team"),
    "Finance": ("finance", "financial", "accounting", "accounts"),
    "Sales": ("sales", "selling"),
    "IT": ("information technology", "tech", "technical"),
    "Google Drive": ("google drive", "drive"),
    "Your private notes": (
        "my notes",
        "my note",
        "private note",
        "private notes",
        "personal notes",
        "personal note",
        "own note",
        "own notes",
    ),
}
_OWN_NOTES = re.compile(
    r"\bmy\s+(?:own\s+|private\s+|personal\s+)?notes?\b(?!\s+(?:on|about)\b)", re.IGNORECASE
)
# "it" is an everyday word, so IT counts only written in capitals or next to a document word.
_IT_PATTERN = re.compile(
    r"\bit[- ](?:policies|policy|documents|docs|related|team)\b", re.IGNORECASE
)
_IT_CAPS = re.compile(r"\bIT\b")


def _names_area(question: str, area: str) -> bool:
    text = question.lower()
    if area == "IT" and (_IT_CAPS.search(question) or _IT_PATTERN.search(question)):
        return True
    words = _AREA_WORDS.get(area, (area.lower(),))
    return any(re.search(rf"\b{re.escape(w)}\b", text) for w in words)


def documents_for_areas(
    question: str, documents: Sequence[VisibleDocument]
) -> list[VisibleDocument]:
    """The user's documents in every area the question names (spec 013 FR-007). Private notes
    only when the question asks for them."""
    areas = {_area(d) for d in documents}
    named = {a for a in areas if _names_area(question, a)}
    return [d for d in documents if _area(d) in named]


def paragraph_per_title(text: str, titles: Sequence[str]) -> str:
    """Start each "Title:" the model wrote mid-text on its own paragraph (spec 013 FR-009)."""
    out = text.strip()
    for title in dict.fromkeys(t for t in titles if t):
        out = re.sub(rf"\s+(?={re.escape(title)}:)", "\n\n", out)
    return re.sub(r"\n{3,}", "\n\n", out)


# --- spec 013 FR-010: "which documents can I access?" without the classifier --------------

# Every word of such a question must be one of these (after the normalising below); any other
# word sends the question through the normal input check and intent step.
_CATALOG_WORDS = frozenset(
    [
        "which",
        "what",
        "whats",
        "list",
        "show",
        "tell",
        "give",
        "me",
        "my",
        "i",
        "im",
        "do",
        "does",
        "did",
        "have",
        "has",
        "got",
        "can",
        "could",
        "may",
        "might",
        "see",
        "read",
        "view",
        "open",
        "use",
        "get",
        "access",
        "accessible",
        "allowed",
        "permitted",
        "permission",
        "permissions",
        "right",
        "rights",
        "to",
        "the",
        "a",
        "an",
        "all",
        "of",
        "for",
        "am",
        "are",
        "is",
        "on",
        "in",
        "about",
        "ask",
        "available",
        "there",
        "any",
        "please",
        "us",
        "you",
        "we",
        "our",
        "under",
        "with",
        "documents",
        "document",
        "files",
        "file",
        "docs",
        "doc",
        "policy",
    ]
)
# At least one of these must appear, so "what can I do" is not a document-list question.
_CATALOG_CORE = frozenset(
    {
        "document",
        "documents",
        "file",
        "files",
        "docs",
        "doc",
        "policy",
        "access",
        "permission",
        "permissions",
    }
)
# ... and one of these, so a follow-up such as "the policy" stays a normal question.
_CATALOG_ASK = frozenset({"which", "what", "whats", "list", "show"})
_CATALOG_MAX_WORDS = 12


def is_catalog_question(question: str) -> bool:
    """True when the whole question only asks which documents/policies the user may see."""
    text = question.lower().replace("\u2019", "'")
    text = re.sub(r"'s\b|'", " ", text)
    text = re.sub(r"\bpolic\w*", "policy", text)
    words = re.findall(r"[a-z]+", text)
    if not words or len(words) > _CATALOG_MAX_WORDS:
        return False
    if re.search(r"[^a-z\s?.!,']", question.lower().replace("\u2019", "'")):
        return False  # digits, quotes, colons, brackets ...: not a plain list question
    return (
        all(w in _CATALOG_WORDS for w in words)
        and any(w in _CATALOG_CORE for w in words)
        and any(w in _CATALOG_ASK for w in words)
    )


# --- spec 013 FR-012: "tell me about my profile" -----------------------------------------

_PROFILE_PATTERN = re.compile(
    r"\b(?:profile|account details|my details|my info(?:rmation)?|personal (?:details?|info(?:rmation)?|data)"
    r"|who am i|(?:which|what) groups?|my groups?|my role|my account)\b"
)
_NOT_PROFILE = re.compile(r"\b(?:notes?|documents?|docs?|files?|leave|polic\w*|salary|payroll)\b")


_SHORT_REPLY_WORDS = 4


def search_question(question: str, history: Sequence[Turn]) -> str:
    """Spec 003 FR-059: the text to search with. A short reply to the assistant's own
    clarifying question ("Which policy?" -> "leave") is searched together with the user's
    previous question ("leave policy"), so the reply keeps its meaning. Only the user's own
    earlier words are added, never an answer or document text; the ACL filter is unchanged."""
    if not history:
        return question
    last = history[-1]
    if not last.answer.rstrip().endswith("?") or len(question.split()) > _SHORT_REPLY_WORDS:
        return question
    return f"{question.strip()} {last.question.strip()}"


def is_profile_question(question: str) -> bool:
    """True for questions about the user's own account, not their notes or documents."""
    text = question.lower()
    text = re.sub(r"\bper(?:o|so|os)n(?:a|e)l\b", "personal", text)  # "perosnal", "personel"
    text = re.sub(r"\bprofil\b", "profile", text)
    return bool(_PROFILE_PATTERN.search(text)) and not _NOT_PROFILE.search(text)


def profile_text(
    company: str | None, groups: Sequence[str], documents: Sequence[VisibleDocument], role: str
) -> str:
    lines = ["Your profile:", ""]
    if company:
        lines.append(f"\u2022 Company: {company}")
    lines.append(f"\u2022 Groups: {', '.join(groups) if groups else 'none'}")
    lines.append(f"\u2022 Role: {'Administrator' if role == 'admin' else 'Member'}")
    lines.append(f"\u2022 Documents you can access: {len(documents)}")
    lines += [
        "",
        (
            'Ask "Which documents can I access?" for the list, "What is in my personal notes?" '
            'for your own notes, or "How many leave days did I take?" for your leave records.'
        ),
    ]
    return "\n".join(lines)
