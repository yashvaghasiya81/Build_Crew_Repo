"""Ingestion: local source folder -> documents, chunks with ACLs, and data tables (spec 002).

Other modules import only from here. The request-serving API never imports this package
(it would put the sync role's credentials in reach; FR-066).
"""

from rag.ingestion.base import (
    SYNC_LOCK_KEY,
    Issue,
    ManifestUnusable,
    SkipReason,
    SourceMissing,
    SyncRefused,
    SyncReport,
)
from rag.ingestion.service import run_sync, sync

__all__ = [
    "SYNC_LOCK_KEY",
    "Issue",
    "ManifestUnusable",
    "SkipReason",
    "SourceMissing",
    "SyncRefused",
    "SyncReport",
    "run_sync",
    "sync",
]
