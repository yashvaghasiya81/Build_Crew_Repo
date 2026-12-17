"""Shared plumbing any module may import: settings, data policy, db, audit, logging."""

from rag.shared.audit import AuditRecord, write_audit
from rag.shared.data_policy import DataPolicyError, enforce_data_policy
from rag.shared.db import make_engine, normalize_url, user_session
from rag.shared.logging import configure_logging, get_logger
from rag.shared.settings import DataMode, Settings, get_settings

__all__ = [
    "AuditRecord",
    "DataMode",
    "DataPolicyError",
    "Settings",
    "configure_logging",
    "enforce_data_policy",
    "get_logger",
    "get_settings",
    "make_engine",
    "normalize_url",
    "user_session",
    "write_audit",
]
