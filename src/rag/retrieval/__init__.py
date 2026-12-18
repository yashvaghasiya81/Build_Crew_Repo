"""Retrieval (spec 003): hybrid semantic + keyword search over the chunks a user may see.

Other modules import only from here.
"""

from rag.retrieval.base import ChunkSearch, Reranker
from rag.retrieval.config import RetrievalConfig
from rag.retrieval.fusion import reciprocal_rank_fusion
from rag.retrieval.pg_search import APP_ACL_FILTER, PgChunkSearch
from rag.retrieval.service import Retriever, SessionFactory

__all__ = [
    "APP_ACL_FILTER",
    "ChunkSearch",
    "PgChunkSearch",
    "Reranker",
    "RetrievalConfig",
    "Retriever",
    "SessionFactory",
    "reciprocal_rank_fusion",
]
