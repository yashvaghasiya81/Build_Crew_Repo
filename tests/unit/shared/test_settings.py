import pytest
from pydantic import ValidationError

from rag.shared import Settings

REQUIRED_ENV = {
    "DATABASE_URL": "postgresql://rag_app:pw@localhost:5432/rag_assistant",
    "REDIS_URL": "redis://localhost:6379/0",
    "JWT_SECRET": "x" * 32,
}


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for key in ("DATABASE_URL", "REDIS_URL", "JWT_SECRET", "DATA_MODE", "JWT_TTL_MINUTES"):
        monkeypatch.delenv(key, raising=False)
    for key, value in REQUIRED_ENV.items():
        monkeypatch.setenv(key, value)
    return monkeypatch


def test_reads_required_values_from_environment(env: pytest.MonkeyPatch) -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.database_url == REQUIRED_ENV["DATABASE_URL"]
    assert s.redis_url == REQUIRED_ENV["REDIS_URL"]
    assert s.jwt_secret.get_secret_value() == REQUIRED_ENV["JWT_SECRET"]


def test_defaults_are_safe(env: pytest.MonkeyPatch) -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.data_mode == "synthetic"
    assert s.jwt_ttl_minutes == 15


def test_missing_database_url_fails(env: pytest.MonkeyPatch) -> None:
    env.delenv("DATABASE_URL")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_unknown_data_mode_is_rejected(env: pytest.MonkeyPatch) -> None:
    env.setenv("DATA_MODE", "production")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_secret_is_not_shown_in_repr(env: pytest.MonkeyPatch) -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert REQUIRED_ENV["JWT_SECRET"] not in repr(s)
