"""Retrieval contracts: the chunk search (semantic and keyword) and the optional reranker."""

import uuid
from collections.abc import Sequence
from typing import Protocol

from sqlalchemy.orm import Session

from rag.access import User
from rag.shared import RetrievedChunk, VisibleDocument


class ChunkSearch(Protocol):
    """Searches only chunks `user` may see. Implementations filter by the user's id and
    groups in the query AND run inside a `user_session`, so RLS applies as well."""

    def semantic(
        self, session: Session, user: User, query_vector: Sequence[float], n: int
    ) -> list[RetrievedChunk]: ...

    def keyword(
        self, session: Session, user: User, question: str, n: int
    ) -> list[RetrievedChunk]: ...

    def documents(self, session: Session, user: User) -> list[VisibleDocument]:
        """The documents `user` may see, metadata only (spec 013)."""
        ...

    def profile(self, session: Session, user: User) -> tuple[str | None, list[str]]:
        """The user's company name and group names (spec 013 FR-012)."""
        ...

    def document_chunks(
        self, session: Session, user: User, document_ids: Sequence[uuid.UUID], per_document: int
    ) -> list[RetrievedChunk]:
        """The first `per_document` chunks of each listed document `user` may see (spec 013)."""
        ...


class Reranker(Protocol):
    def rerank(self, question: str, chunks: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
        """Reorder `chunks`; never add one (spec 003 FR-057)."""
        ...
