"""Retrieval contracts: the chunk search (semantic and keyword) and the optional reranker."""

from collections.abc import Sequence
from typing import Protocol

from sqlalchemy.orm import Session

from rag.access import User
from rag.shared import RetrievedChunk


class ChunkSearch(Protocol):
    """Searches only chunks `user` may see. Implementations filter by the user's id and
    groups in the query AND run inside a `user_session`, so RLS applies as well."""

    def semantic(
        self, session: Session, user: User, query_vector: Sequence[float], n: int
    ) -> list[RetrievedChunk]: ...

    def keyword(
        self, session: Session, user: User, question: str, n: int
    ) -> list[RetrievedChunk]: ...


class Reranker(Protocol):
    def rerank(self, question: str, chunks: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
        """Reorder `chunks`; never add one (spec 003 FR-057)."""
        ...
