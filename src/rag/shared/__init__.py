"""Shared plumbing any module may import: settings, data policy, db, audit, logging,
embeddings, and the value types the spec 003/004 layers exchange."""

from rag.shared.audit import AuditRecord, write_audit
from rag.shared.data_policy import DataPolicyError, enforce_data_policy
from rag.shared.db import make_engine, normalize_url, user_session
from rag.shared.embeddings import Embedder, SentenceTransformerEmbedder, get_embedder
from rag.shared.llm import (
    AdkBackend,
    ModelClient,
    ModelConfigError,
    ModelReply,
    ModelRouter,
    ModelUnavailable,
    TaskRoute,
    check_model_ids,
    load_model_routes,
    load_timeouts,
)
from rag.shared.logging import configure_logging, get_logger
from rag.shared.settings import DataMode, Settings, get_settings
from rag.shared.types import (
    AnswerDraft,
    CatalogTable,
    Citation,
    CitationKind,
    DataOutcome,
    DataOutcomeKind,
    InputVerdict,
    IntentLabel,
    IntentResult,
    OutputVerdict,
    QueryResult,
    RetrievedChunk,
    Turn,
    ValidQuery,
)

__all__ = [
    "AdkBackend",
    "AnswerDraft",
    "AuditRecord",
    "CatalogTable",
    "Citation",
    "CitationKind",
    "DataMode",
    "DataOutcome",
    "DataOutcomeKind",
    "DataPolicyError",
    "Embedder",
    "InputVerdict",
    "IntentLabel",
    "IntentResult",
    "ModelClient",
    "ModelConfigError",
    "ModelReply",
    "ModelRouter",
    "ModelUnavailable",
    "OutputVerdict",
    "QueryResult",
    "RetrievedChunk",
    "SentenceTransformerEmbedder",
    "Settings",
    "TaskRoute",
    "Turn",
    "ValidQuery",
    "check_model_ids",
    "configure_logging",
    "enforce_data_policy",
    "get_embedder",
    "get_logger",
    "get_settings",
    "load_model_routes",
    "load_timeouts",
    "make_engine",
    "normalize_url",
    "user_session",
    "write_audit",
]
