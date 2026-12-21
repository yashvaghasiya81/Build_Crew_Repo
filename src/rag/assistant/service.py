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
import time
import uuid
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any

from rag.access import User
from rag.assistant import responses
from rag.assistant.base import (
    AnswerStep,
    AuditWriter,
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
    get_logger,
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

    def chat(self, user: User, question: str, session_id: uuid.UUID | None = None) -> ChatResult:
        """Answer one question for `user`. Raises `ChatFailed` (no detail) on any failure."""
        request_id = uuid.uuid4()
        started = time.perf_counter()
        trace = _Trace()
        try:
            history = self._history(user, session_id)
            result = self._run(user, question, history, trace)
            trace.outcome = result.kind
            trace.route = result.route  # the route that produced the response
            if session_id is not None and self._conversation is not None:
                self._conversation.append(user.id, session_id, Turn(question, result.answer))
            return result
        except Exception as exc:
            trace.outcome = "error"
            # The cause stays out of the message and the logs (it may quote document text).
            raise ChatFailed("chat request failed") from exc
        finally:
            latency_ms = int((time.perf_counter() - started) * 1000)
            self._finish(request_id, user, trace, latency_ms)

    # --- the pipeline -------------------------------------------------------------------

    def _run(self, user: User, question: str, history: Sequence[Turn], trace: _Trace) -> ChatResult:
        verdict = self._input_guard.check_input(question)
        trace.guardrail_actions["input"] = dict(verdict.actions)
        if not verdict.allowed:
            return ChatResult("refused", responses.REFUSED, (), "refused")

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
        if intent.label == "unclear":
            follow_up = intent.follow_up or responses.DEFAULT_FOLLOW_UP
            draft = ChatResult("follow_up", follow_up, (), "unclear", follow_up=True)
            return self._guard(user, draft, trace)
        if intent.label == "sql":
            return self._sql(user, question, history, trace)
        if intent.label == "both":
            return self._both(user, question, history, trace)
        return self._vector(user, question, history, trace)

    # --- the routes ---------------------------------------------------------------------

    def _vector(
        self, user: User, question: str, history: Sequence[Turn], trace: _Trace
    ) -> ChatResult:
        chunks = self._retrieve(question, user, trace)
        if chunks:
            return self._documents_answer(user, question, chunks, history, "vector", trace)
        if self._data_route is None:  # documents-only deployment: nothing to fall back to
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
        chunks = self._retrieve(question, user, trace)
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
                contextvars.copy_context().run, self._retriever.retrieve, question, user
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
    ) -> ChatResult:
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
