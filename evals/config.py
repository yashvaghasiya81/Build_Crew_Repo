"""Eval configuration: `evals/config.yaml`, `evals/thresholds.yaml`, and the owner connection.

`MIGRATION_DATABASE_URL` (the `rag_owner` login) is read by the harness only, for ground truth
and audit reads; the pipeline itself always runs as `rag_app` (security invariant 3).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

EVALS_DIR = Path(__file__).resolve().parent
DATASET_PATH = EVALS_DIR / "datasets" / "golden.yaml"
CONFIG_PATH = EVALS_DIR / "config.yaml"
THRESHOLDS_PATH = EVALS_DIR / "thresholds.yaml"
RESULTS_DIR = EVALS_DIR / "results"


class EvalSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    migration_database_url: str = ""
    data_mode: str = "synthetic"
    # Phoenix dashboard settings, read from .env (the eval code reads them from os.environ).
    phoenix_api_key: str = ""
    phoenix_collector_endpoint: str = ""
    phoenix_base_url: str = ""


class JudgeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    throttle_seconds: float = 4.0
    timeout_seconds: float = 60.0
    context_precision_k: int = 3   # chunks judged for context precision (cost cap)


class EvalConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pause_seconds: float = 4.0  # between questions, to stay under the free-tier request limit
    retries: int = 2  # extra attempts for a question whose pipeline call failed
    k_values: list[int] = Field(default_factory=lambda: [1, 3, 8])
    suites: list[str] = Field(
        default_factory=lambda: [
            "security",
            "routing",
            "retrieval",
            "generation",
            "sql",
            "conversation",
            "robustness",
            "cache",
            "ops",
        ]
    )
    judge: JudgeConfig = Field(default_factory=JudgeConfig)


def load_config(path: Path = CONFIG_PATH) -> EvalConfig:
    with path.open(encoding="utf-8") as f:
        return EvalConfig.model_validate(yaml.safe_load(f) or {})


def load_thresholds(path: Path = THRESHOLDS_PATH) -> dict[str, Any]:
    with path.open(encoding="utf-8") as f:
        return dict(yaml.safe_load(f) or {})


def owner_url(settings: EvalSettings) -> str:
    if not settings.migration_database_url:
        raise RuntimeError("MIGRATION_DATABASE_URL is not set (the rag_owner URL)")
    return settings.migration_database_url
