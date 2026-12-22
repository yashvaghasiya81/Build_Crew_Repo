"""Entry point of retrieval/: `Retriever.retrieve(question, user)`.

One transaction per question, opened by `sessions(user.id)`: in production that is
`user_session(engine, user_id)` on the `rag_app` engine, so `app.user_id` is set and RLS
applies; the search adds the app-level ACL filter on top (security invariant 3).
"""

import uuid
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager

from sqlalchemy.orm import Session

from rag.access import User
from rag.retrieval.base import ChunkSearch, Reranker
from rag.retrieval.config import RetrievalConfig
from rag.retrieval.fusion import reciprocal_rank_fusion
from rag.shared import Embedder, RetrievedChunk, VisibleDocument

SessionFactory = Callable[[uuid.UUID], AbstractContextManager[Session]]


class Retriever:
    def __init__(
        self,
        sessions: SessionFactory,
        search: ChunkSearch,
        embedder: Embedder,
        config: RetrievalConfig,
        reranker: Reranker | None = None,
    ) -> None:
        self._sessions = sessions
        self._search = search
        self._embedder = embedder
        self._config = config
        self._reranker = reranker

    def retrieve(self, question: str, user: User) -> list[RetrievedChunk]:
        """The top-k chunks `user` may see for `question`, semantic and keyword fused."""
        query_vector = self._embedder.embed([question])[0]
        n = self._config.candidates
        with self._sessions(user.id) as session:
            semantic = self._search.semantic(session, user, query_vector, n)
            keyword = self._search.keyword(session, user, question, n)
        fused = reciprocal_rank_fusion(
            [semantic, keyword],
            k=self._config.rerank_candidates if self._reranker is not None else self._config.top_k,
            rrf_k=self._config.rrf_k,
        )
        if self._reranker is None:
            return fused
        return self._rerank(question, fused)

    def list_documents(self, user: User) -> list[VisibleDocument]:
        """Every document `user` may see (spec 013 FR-002): app filter + RLS, one session."""
        with self._sessions(user.id) as session:
            return self._search.documents(session, user)

    def profile(self, user: User) -> tuple[str | None, list[str]]:
        """The user's company and group names, read in the user's own session (FR-012)."""
        with self._sessions(user.id) as session:
            return self._search.profile(session, user)

    def document_chunks(
        self, user: User, document_ids: Sequence[uuid.UUID], per_document: int = 2
    ) -> list[RetrievedChunk]:
        """The opening chunks of the given documents, only those `user` may see (spec 013)."""
        if not document_ids:
            return []
        with self._sessions(user.id) as session:
            return self._search.document_chunks(session, user, document_ids, per_document)

    def _rerank(self, question: str, fused: list[RetrievedChunk]) -> list[RetrievedChunk]:
        assert self._reranker is not None
        allowed = {c.chunk_id for c in fused}
        try:
            reranked = self._reranker.rerank(question, fused)
        except Exception:  # noqa: BLE001 - any reranker failure is survivable
            reranked = fused  # FR-058: any reranker failure keeps the fused order
        # FR-057: the reranker may only reorder; anything it adds is dropped.
        kept = [c for c in reranked if c.chunk_id in allowed][: self._config.top_k]
        return [
            RetrievedChunk(c.chunk_id, c.document_id, c.document_title, c.ordinal, c.text, rank)
            for rank, c in enumerate(kept, start=1)
        ]
