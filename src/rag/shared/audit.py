"""One audit record per request: who asked, which route, what was used, how long."""

import json
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

Route = Literal["vector", "sql", "both", "unclear", "refused"]

_INSERT = text("""
    INSERT INTO audit_log (request_id, user_id, route, chunk_ids, document_ids,
                           sql_text, model, guardrail_actions, latency_ms)
    VALUES (:request_id, :user_id, :route, CAST(:chunk_ids AS uuid[]),
            CAST(:document_ids AS uuid[]), :sql_text, :model,
            CAST(:guardrail_actions AS jsonb), :latency_ms)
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
        },
    )
