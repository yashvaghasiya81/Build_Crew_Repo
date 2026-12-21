"""One audit record per request: who asked, which route, what was used, how long."""

import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

Route = Literal["vector", "sql", "both", "unclear", "refused", "catalog", "overview"]
Intent = Literal["vector", "sql", "both", "unclear", "catalog", "overview"]
Fallback = Literal["vector_to_sql", "sql_to_vector"]
Outcome = Literal[
    "answer", "follow_up", "no_answer", "refused", "not_available", "withheld", "error"
]

_INSERT = text("""
    INSERT INTO audit_log (request_id, user_id, route, chunk_ids, document_ids,
                           sql_text, model, guardrail_actions, latency_ms,
                           intent, intent_confidence, models, outcome, cache_hit,
                           sql_reject_reason, sql_row_count, fallback, routes_run)
    VALUES (:request_id, :user_id, :route, CAST(:chunk_ids AS uuid[]),
            CAST(:document_ids AS uuid[]), :sql_text, :model,
            CAST(:guardrail_actions AS jsonb), :latency_ms,
            :intent, :intent_confidence, CAST(:models AS text[]), :outcome, :cache_hit,
            :sql_reject_reason, :sql_row_count, :fallback, CAST(:routes_run AS text[]))
""")


@dataclass(frozen=True)
class AuditRecord:
    request_id: uuid.UUID
    user_id: uuid.UUID | None
    route: Route
    latency_ms: int
    chunk_ids: Sequence[uuid.UUID] = ()
    document_ids: Sequence[uuid.UUID] = ()
    sql_text: str | None = None
    model: str | None = None
    guardrail_actions: Mapping[str, Any] = field(default_factory=dict)
    # Spec 003 (migration 0003).
    intent: Intent | None = None
    intent_confidence: float | None = None
    models: Sequence[str] = ()
    outcome: Outcome = "answer"
    cache_hit: bool = False
    # Spec 004 (migration 0004). `sql_text` above holds the query as run, or the raw
    # generated text when rejected; never any row values.
    sql_reject_reason: str | None = None
    sql_row_count: int | None = None
    fallback: Fallback | None = None
    routes_run: Sequence[str] = ()


def write_audit(session: Session, record: AuditRecord) -> None:
    """Insert the record in the caller's transaction (rag_app may insert, never read)."""
    session.execute(
        _INSERT,
        {
            "request_id": record.request_id,
            "user_id": record.user_id,
            "route": record.route,
            "chunk_ids": list(record.chunk_ids),
            "document_ids": list(record.document_ids),
            "sql_text": record.sql_text,
            "model": record.model,
            "guardrail_actions": json.dumps(dict(record.guardrail_actions)),
            "latency_ms": record.latency_ms,
            "intent": record.intent,
            "intent_confidence": record.intent_confidence,
            "models": list(record.models),
            "outcome": record.outcome,
            "cache_hit": record.cache_hit,
            "sql_reject_reason": record.sql_reject_reason,
            "sql_row_count": record.sql_row_count,
            "fallback": record.fallback,
            "routes_run": list(record.routes_run),
        },
    )
