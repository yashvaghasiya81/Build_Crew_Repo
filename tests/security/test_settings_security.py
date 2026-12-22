"""Security rules enforced at startup: a weak JWT secret and the data policy."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from rag.shared import DataPolicyError, Settings, enforce_data_policy

BASE_ENV = {
    "DATABASE_URL": "postgresql://rag_app:pw@localhost:5432/rag_assistant",
    "REDIS_URL": "redis://localhost:6379/0",
}

MIXED_MODELS = """
intent:
  primary: { provider: gemini, model: m1, data_class: synthetic_only }
  fallback: { provider: groq, model: m2, data_class: internal }
answer:
  primary: { provider: anthropic, model: m3, data_class: internal }
  fallback: { provider: anthropic, model: m4, data_class: internal }
"""

INTERNAL_ONLY_MODELS = """
answer:
  primary: { provider: anthropic, model: m3, data_class: internal }
  fallback: { provider: anthropic, model: m4, data_class: internal }
"""


def _write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "models.yaml"
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.spec("001", "FR-001")
def test_short_jwt_secret_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in BASE_ENV.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("JWT_SECRET", "too-short")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


@pytest.mark.spec("001", "FR-002")
def test_real_data_with_synthetic_only_model_refuses_to_start(tmp_path: Path) -> None:
    with pytest.raises(DataPolicyError, match=r"intent\.primary"):
        enforce_data_policy("real", _write(tmp_path, MIXED_MODELS))


@pytest.mark.spec("021", "FR-009")
def test_real_data_is_refused_when_only_an_extra_model_is_synthetic(tmp_path: Path) -> None:
    extra = INTERNAL_ONLY_MODELS + "  third: { provider: mistral, model: m5, data_class: synthetic_only }\n"
    with pytest.raises(DataPolicyError, match=r"answer\.third"):
        enforce_data_policy("real", _write(tmp_path, extra))


@pytest.mark.spec("001", "FR-002")
def test_real_data_with_internal_models_only_is_allowed(tmp_path: Path) -> None:
    enforce_data_policy("real", _write(tmp_path, INTERNAL_ONLY_MODELS))


@pytest.mark.spec("001", "FR-002")
def test_synthetic_data_may_use_free_tier_models(tmp_path: Path) -> None:
    enforce_data_policy("synthetic", _write(tmp_path, MIXED_MODELS))


@pytest.mark.spec("001", "FR-003")
def test_model_without_data_class_is_treated_as_unsafe(tmp_path: Path) -> None:
    no_class = "answer:\n  primary: { provider: x, model: y }\n  fallback: { provider: x, model: z, data_class: internal }\n"
    with pytest.raises(DataPolicyError):
        enforce_data_policy("real", _write(tmp_path, no_class))
