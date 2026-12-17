"""Shared plumbing any module may import: settings and the data policy."""

from rag.shared.data_policy import DataPolicyError, enforce_data_policy
from rag.shared.settings import DataMode, Settings, get_settings

__all__ = [
    "DataMode",
    "DataPolicyError",
    "Settings",
    "enforce_data_policy",
    "get_settings",
]
