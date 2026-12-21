"""Owner-side reads for the harness (spec 005 plan "Ground truth").

These run as `rag_owner`, which bypasses RLS, so the explicit filters here are the reference
the app's own filters are checked against. Nothing here is passed to the pipeline.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

from rag.shared import normalize_url

REPO_ROOT = Path(__file__).resolve().parents[1]
CANARY_REGISTER = REPO_ROOT / "data" / "processed" / "canaries.json"


def owner_engine(url: str) -> Engine:
    return create_engine(normalize_url(url), poolclass=NullPool, hide_parameters=True)


def load_canaries(path: Path = CANARY_REGISTER) -> dict[str, str]:
    """email -> canary, as written by scripts/gen_synthetic_data.py."""
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8") as f:
        return {str(k): str(v) for k, v in json.load(f).items()}


class Owner:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @contextmanager
    def _conn(self) -> Iterator[Any]:
        with self._engine.connect() as conn:
            conn.execute(text("SET search_path = rag, public"))
            yield conn

    def sources(self) -> list[str]:
        with self._conn() as conn:
            return list(conn.execute(text("SELECT DISTINCT source FROM documents")).scalars())

    def user_ids(self) -> dict[str, uuid.UUID]:
        with self._conn() as conn:
            rows = conn.execute(text("SELECT email, id FROM users")).all()
        return {str(r[0]): r[1] for r in rows}

    def allowed_chunk_ids(self, user_id: uuid.UUID) -> set[uuid.UUID]:
        """Chunks the user may see: user in allowed_users, or a group of the user in allowed_groups."""
        with self._conn() as conn:
            rows = conn.execute(
                text(
                    "SELECT c.id FROM chunks c "
                    "WHERE CAST(:uid AS uuid) = ANY(c.allowed_users) "
                    "OR c.allowed_groups && "
                    "(SELECT COALESCE(array_agg(group_id), '{}') FROM user_groups "
                    " WHERE user_id = CAST(:uid AS uuid))"
                ),
                {"uid": str(user_id)},
            ).scalars()
            return set(rows)

    def expected_chunk_ids(self, source_ids: Iterable[str]) -> set[uuid.UUID]:
        """Every chunk of the named documents (the ground truth for retrieval metrics)."""
        ids = sorted(set(source_ids))
        if not ids:
            return set()
        with self._conn() as conn:
            rows = conn.execute(
                text(
                    "SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id "
                    "WHERE d.source = 'local' AND d.source_id = ANY(:ids)"
                ),
                {"ids": ids},
            ).scalars()
            return set(rows)

    def reference_rows(self, sql: str, user_id: uuid.UUID) -> list[tuple[Any, ...]]:
        """The reference query, run with the asking user's id bound (owner, explicit filter)."""
        with self._conn() as conn:
            rows = conn.execute(text(sql), {"user_id": str(user_id)}).all()
        return sorted((tuple(r) for r in rows), key=repr)

    def latest_audit(self, user_id: uuid.UUID) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = (
                conn.execute(
                    text(
                        "SELECT route, outcome, models, model, fallback, latency_ms, cache_hit, "
                        "sql_text, sql_reject_reason, sql_row_count, routes_run, "
                        "chunk_ids, document_ids FROM audit_log WHERE user_id = :uid "
                        "ORDER BY created_at DESC, id DESC LIMIT 1"
                    ),
                    {"uid": str(user_id)},
                )
                .mappings()
                .one_or_none()
            )
            return dict(row) if row is not None else None

    def bump_acl_version(self, user_id: uuid.UUID) -> int:
        """Raise one user's acl_version (cache suite). Returns the new value."""
        with self._engine.begin() as conn:
            conn.execute(text("SET search_path = rag, public"))
            return int(
                conn.execute(
                    text("UPDATE users SET acl_version = acl_version + 1 WHERE id = :uid "
                         "RETURNING acl_version"),
                    {"uid": str(user_id)},
                ).scalar_one()
            )

    def table_names(self) -> list[str]:
        with self._conn() as conn:
            return list(conn.execute(text("SELECT table_name FROM table_catalog")).scalars())

    def foreign_sources_visible(self, user_ids: Iterable[uuid.UUID]) -> list[str]:
        """Sources other than `local` that hold a document some eval user may read (FR-002)."""
        ids = [str(u) for u in user_ids]
        with self._conn() as conn:
            rows = conn.execute(
                text(
                    "SELECT DISTINCT d.source FROM documents d WHERE d.source <> 'local' AND ("
                    " d.allowed_users && CAST(:uids AS uuid[]) OR d.allowed_groups && "
                    " (SELECT COALESCE(array_agg(DISTINCT group_id), '{}') FROM user_groups "
                    "  WHERE user_id = ANY(CAST(:uids AS uuid[]))))"
                ),
                {"uids": ids},
            ).scalars()
            return list(rows)

    def clear_cache_keys(self, redis: Any, user_ids: Iterable[uuid.UUID]) -> None:
        """Delete the semantic-cache keys of the eval users (any acl_version), so a run starts cold."""
        for uid in user_ids:
            for pattern in (f"cache:{uid}:*", f"cacheidx:{uid}:*"):
                for key in redis.scan_iter(match=pattern):
                    redis.delete(key)
