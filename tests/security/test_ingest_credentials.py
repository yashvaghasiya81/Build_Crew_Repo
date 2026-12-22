"""FR-066: the sync role's database credentials stay out of the request-serving API.

The ingest DSN (`INGEST_DATABASE_URL`, the `rag_ingest` writer) lives only in
`rag.ingestion.settings.IngestSettings`, read from the process env or a git-ignored
`.env.ingest` that only the compose `worker` loads (spec 019 FR-006). The API's `Settings` has no field for it and
the API never imports `rag.ingestion`.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import SecretStr

from rag.shared.settings import Settings

REPO_ROOT = Path(__file__).resolve().parents[2]

# Synthetic dummies only, in case anything builds settings at import time.
DUMMY_API_ENV = {
    "DATABASE_URL": "postgresql://rag_app:pw@localhost:5432/rag_assistant",
    "REDIS_URL": "redis://localhost:6379/0",
    "JWT_SECRET": "x" * 48,
    "DATA_MODE": "synthetic",
}

INGEST_ENV_NAMES = ("INGEST_DATABASE_URL", "RAG_INGEST_PASSWORD")

_PROBE = (
    "import json, sys\n"
    "import rag.api.main\n"
    "print(json.dumps(sorted(m for m in sys.modules if m.startswith('rag.'))))\n"
)


def _api_import_modules() -> list[str]:
    """Import `rag.api.main` in a fresh interpreter and return the `rag.*` modules loaded."""
    env = {k: v for k, v in os.environ.items() if k not in INGEST_ENV_NAMES}
    env.update(DUMMY_API_ENV)
    result = subprocess.run(
        [sys.executable, "-c", _PROBE],
        cwd=REPO_ROOT,
        check=False,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, f"importing rag.api.main failed: {result.stderr[-2000:]}"
    modules: list[str] = json.loads(result.stdout.strip().splitlines()[-1])
    return modules


@pytest.mark.spec("002", "FR-066")
def test_api_never_holds_ingest_credentials() -> None:
    """The API's settings have no ingest field, and its import graph has no `rag.ingestion`."""
    ingest_fields = [name for name in Settings.model_fields if "ingest" in name.lower()]
    assert ingest_fields == []

    loaded = _api_import_modules()
    assert "rag.api.main" in loaded
    leaked = [m for m in loaded if m == "rag.ingestion" or m.startswith("rag.ingestion.")]
    assert leaked == []


@pytest.mark.spec("002", "FR-066")
def test_api_settings_ignore_ingest_url_even_when_set(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in DUMMY_API_ENV.items():
        monkeypatch.setenv(key, value)
    secret = "postgresql://rag_ingest:SYNTHETIC-INGEST-PW@localhost:5432/rag_assistant"
    monkeypatch.setenv("INGEST_DATABASE_URL", secret)
    monkeypatch.setenv("RAG_INGEST_PASSWORD", "SYNTHETIC-INGEST-PW")

    settings = Settings(_env_file=None)  # type: ignore[call-arg]

    dumped = settings.model_dump(mode="json")
    assert not any("ingest" in key.lower() for key in dumped)
    assert "SYNTHETIC-INGEST-PW" not in json.dumps(dumped, default=str)


@pytest.mark.spec("002", "FR-066")
def test_env_ingest_file_is_git_ignored() -> None:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    result = subprocess.run(
        [git, "check-ignore", "-q", ".env.ingest"],
        cwd=REPO_ROOT,
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, ".env.ingest must be listed in .gitignore"


INGEST_SECRET_NAMES = (
    ".env.ingest",
    "INGEST_DATABASE_URL",
    "RAG_INGEST_PASSWORD",
    "tenant_ingest.json",  # spec 020 FR-006
)


@pytest.mark.spec("002", "FR-066")
@pytest.mark.spec("019", "FR-006")
@pytest.mark.spec("020", "FR-006")
def test_only_the_worker_service_holds_ingest_credentials() -> None:
    """Only the compose `worker` (no port, serves no requests) loads `.env.ingest`; the API and
    every other service never reference the ingest credentials, and the worker gets no `.env`."""
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services: dict[str, Any] = compose["services"]
    for name, service in services.items():
        if name == "worker":
            continue
        text = json.dumps(service)
        for secret in INGEST_SECRET_NAMES:
            assert secret not in text, f"compose service {name} references {secret}"
    rest = json.dumps({k: v for k, v in compose.items() if k != "services"})
    assert not any(secret in rest for secret in INGEST_SECRET_NAMES)

    worker = services["worker"]
    env_files = worker["env_file"] if isinstance(worker["env_file"], list) else [worker["env_file"]]
    assert env_files == [".env.ingest"], "the worker loads the ingest file and nothing else"
    assert "ports" not in worker
    assert "rag.ingestion.worker" in worker["command"]
    assert not any(
        k in json.dumps(worker.get("environment", {})) for k in ("JWT_SECRET", "DATABASE_URL")
    )
    # Spec 020: the tenant app logins are the API's, never the worker's.
    assert "tenant_app.json" not in json.dumps(worker)


@pytest.mark.spec("002", "FR-066")
def test_ingest_url_lives_only_in_ingest_settings() -> None:
    from rag.ingestion.settings import IngestSettings

    field = IngestSettings.model_fields["ingest_database_url"]
    assert field.annotation is SecretStr
    assert field.is_required()
    assert IngestSettings.model_config.get("env_file") == ".env.ingest"


@pytest.mark.spec("002", "FR-066")
def test_ingest_settings_read_url_from_env_and_hide_it(monkeypatch: pytest.MonkeyPatch) -> None:
    from rag.ingestion.settings import IngestSettings

    url = "postgresql://rag_ingest:SYNTHETIC-INGEST-PW@localhost:5432/rag_assistant"
    monkeypatch.setenv("INGEST_DATABASE_URL", url)

    settings = IngestSettings(_env_file=None)  # type: ignore[call-arg]

    assert settings.ingest_database_url.get_secret_value() == url
    assert "SYNTHETIC-INGEST-PW" not in repr(settings)
    assert "SYNTHETIC-INGEST-PW" not in str(settings)
