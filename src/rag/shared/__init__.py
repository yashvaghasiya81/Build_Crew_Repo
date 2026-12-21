"""Shared plumbing any module may import: settings, data policy, db, audit, logging,
embeddings, and the value types the spec 003/004 layers exchange."""

from rag.shared.audit import AuditRecord, write_audit
from rag.shared.data_policy import DataPolicyError, enforce_channel_policy, enforce_data_policy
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
from rag.shared.rate_limit import RateLimitConfig, RateLimited, RateLimiter
from rag.shared.settings import DataMode, Settings, get_settings
from rag.shared.tenancy import CUBEGLE_SLUG, CUBEGLE_TENANT_ID, is_valid_slug
from rag.shared.titles import PRIVATE_NOTE_NAME, is_private_note, readable_title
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
    VisibleDocument,
)
from rag.shared.usage import TokenMeter, metering, record_tokens

__all__ = [
    "CUBEGLE_SLUG",
    "CUBEGLE_TENANT_ID",
    "PRIVATE_NOTE_NAME",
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
    "RateLimitConfig",
    "RateLimited",
    "RateLimiter",
    "RetrievedChunk",
    "SentenceTransformerEmbedder",
    "Settings",
    "TaskRoute",
    "TokenMeter",
    "Turn",
    "ValidQuery",
    "VisibleDocument",
    "check_model_ids",
    "configure_logging",
    "enforce_channel_policy",
    "enforce_data_policy",
    "get_embedder",
    "get_logger",
    "get_settings",
    "is_private_note",
    "is_valid_slug",
    "load_model_routes",
    "load_timeouts",
    "make_engine",
    "metering",
    "normalize_url",
    "readable_title",
    "record_tokens",
    "user_session",
    "write_audit",
]
