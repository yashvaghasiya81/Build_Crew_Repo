"""`ChunkSearch` on Postgres: pgvector HNSW for meaning, full-text search for words.

Both queries carry the app-level ACL filter (`acl_filter`) and must run inside a
`user_session` as `rag_app`, where the `chunks_acl` RLS policy applies too (security
invariant 3: two independent layers, spec 003 FR-019, FR-020).

Semantic search turns on pgvector's iterative index scan, so when most of the nearest
chunks are filtered out (a restrictive ACL) the index keeps scanning until it has `n`
visible rows (FR-021). `relaxed_order` may return rows slightly out of order, so the
result is materialized and re-sorted by distance.
"""

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from rag.access import User
from rag.retrieval.config import RetrievalConfig
from rag.shared import RetrievedChunk, VisibleDocument

# The app-level ACL filter. Bind parameters only; the user's tenant and groups come from the DB
# via `access` for this request, independently of RLS's own `app_current_tenant()` and
# `app_current_groups()` (spec 015 FR-005: the tenant is checked by both layers too).
APP_ACL_FILTER = (
    "(c.tenant_id = CAST(:tid AS uuid) AND "
    "(CAST(:uid AS uuid) = ANY (c.allowed_users) OR c.allowed_groups && CAST(:gids AS uuid[])))"
)

_SEMANTIC = """
    WITH nearest AS MATERIALIZED (
        SELECT c.id, c.document_id, c.ordinal, c.text,
               c.embedding <=> CAST(:qvec AS vector) AS distance
        FROM chunks c
        WHERE c.embedding IS NOT NULL AND {acl}
        ORDER BY c.embedding <=> CAST(:qvec AS vector)
        LIMIT :n
    )
    SELECT n.id, n.document_id, d.title, n.ordinal, n.text
    FROM nearest n JOIN documents d ON d.id = n.document_id
    ORDER BY n.distance, n.id
"""

# OR of the question's lexemes: a chunk matching any content word is a candidate, ranked
# by cover density. plainto_tsquery only emits sanitized lexemes, so the rewrite is safe.
_KEYWORD = """
    WITH q AS (
        SELECT CAST(NULLIF(replace(CAST(plainto_tsquery('english', :question) AS text),
                                   ' & ', ' | '), '') AS tsquery) AS query
    )
    SELECT c.id, c.document_id, d.title, c.ordinal, c.text
    FROM q, chunks c JOIN documents d ON d.id = c.document_id
    WHERE q.query IS NOT NULL AND c.tsv @@ q.query AND {acl}
    ORDER BY ts_rank_cd(c.tsv, q.query) DESC, c.id
    LIMIT :n
"""


# The documents a user may see (spec 013): same ACL as the chunk searches, on `documents`,
# whose `documents_acl` RLS policy applies too. Metadata only, no text.
_DOCUMENTS = """
    SELECT d.id, d.source, d.source_id, d.title
    FROM documents d
    WHERE {acl}
    ORDER BY d.source, d.source_id
"""


# The first chunks of chosen documents (spec 013 overview): same ACL again, so an id the user
# may not see returns nothing, whatever the caller passed.
_DOCUMENT_CHUNKS = """
    SELECT id, document_id, title, ordinal, text FROM (
        SELECT c.id, c.document_id, d.title, c.ordinal, c.text,
               row_number() OVER (PARTITION BY c.document_id ORDER BY c.ordinal) AS nth
        FROM chunks c JOIN documents d ON d.id = c.document_id
        WHERE c.document_id = ANY (CAST(:doc_ids AS uuid[])) AND {acl}
    ) ranked
    WHERE nth <= :per_document
    ORDER BY document_id, ordinal
"""


def _vector_literal(values: Sequence[float]) -> str:
    return "[" + ",".join(f"{float(v):.7g}" for v in values) + "]"


class PgChunkSearch:
    """The production `ChunkSearch`. `acl_filter` is a class attribute only so the RLS
    test can prove the database layer alone; product code never changes it."""

    acl_filter: str = APP_ACL_FILTER

    def __init__(self, config: RetrievalConfig) -> None:
        self._config = config

    @property
    def semantic_sql(self) -> str:
        return _SEMANTIC.format(acl=self.acl_filter)

    @property
    def keyword_sql(self) -> str:
        return _KEYWORD.format(acl=self.acl_filter)

    def semantic_params(self, user: User, query_vector: Sequence[float], n: int) -> dict[str, Any]:
        return {**self._acl_params(user), "qvec": _vector_literal(query_vector), "n": n}

    def prepare_semantic(self, session: Session) -> None:
        """Per-transaction index settings (`set_config(..., true)` is `SET LOCAL`)."""
        session.execute(
            text(
                "SELECT set_config('hnsw.iterative_scan', :mode, true), "
                "set_config('hnsw.ef_search', :ef, true)"
            ),
            {"mode": self._config.hnsw_iterative_scan, "ef": str(self._config.hnsw_ef_search)},
        )

    def semantic(
        self, session: Session, user: User, query_vector: Sequence[float], n: int
    ) -> list[RetrievedChunk]:
        self.prepare_semantic(session)
        rows = session.execute(
            text(self.semantic_sql), self.semantic_params(user, query_vector, n)
        ).all()
        return [_chunk(row, rank) for rank, row in enumerate(rows, start=1)]

    def keyword(self, session: Session, user: User, question: str, n: int) -> list[RetrievedChunk]:
        rows = session.execute(
            text(self.keyword_sql), {**self._acl_params(user), "question": question, "n": n}
        ).all()
        return [_chunk(row, rank) for rank, row in enumerate(rows, start=1)]

    @property
    def documents_sql(self) -> str:
        return _DOCUMENTS.format(acl=self.acl_filter.replace("c.", "d."))

    def documents(self, session: Session, user: User) -> list[VisibleDocument]:
        rows = session.execute(text(self.documents_sql), self._acl_params(user)).all()
        return [VisibleDocument(row.source, row.source_id, row.title, row.id) for row in rows]

    def profile(self, session: Session, user: User) -> tuple[str | None, list[str]]:
        """The user's company name and group names (spec 013 FR-012); own tenant only."""
        row = session.execute(
            text(
                "SELECT (SELECT name FROM tenants WHERE id = :tenant) AS company, "
                "ARRAY(SELECT name FROM groups WHERE id = ANY(CAST(:groups AS uuid[])) "
                "AND tenant_id = :tenant ORDER BY name) AS groups"
            ),
            {"tenant": str(user.tenant_id), "groups": [str(g) for g in user.groups]},
        ).one()
        return row.company, list(row.groups or [])

    @property
    def document_chunks_sql(self) -> str:
        return _DOCUMENT_CHUNKS.format(acl=self.acl_filter)

    def document_chunks(
        self, session: Session, user: User, document_ids: Sequence[uuid.UUID], per_document: int
    ) -> list[RetrievedChunk]:
        params = {
            **self._acl_params(user),
            "doc_ids": [str(d) for d in document_ids],
            "per_document": per_document,
        }
        rows = session.execute(text(self.document_chunks_sql), params).all()
        return [_chunk(row, rank) for rank, row in enumerate(rows, start=1)]

    @staticmethod
    def _acl_params(user: User) -> dict[str, Any]:
        return {
            "tid": str(user.tenant_id),
            "uid": str(user.id),
            "gids": [str(g) for g in sorted(user.groups)],
        }


def _chunk(row: Any, rank: int) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=row.id,
        document_id=row.document_id,
        document_title=row.title,
        ordinal=row.ordinal,
        text=row.text,
        rank=rank,
    )
