"""Settings for the ingestion process only (spec 002, spec 008).

The `rag_ingest` database URL and every source credential live here and nowhere else: not in
`rag.shared.Settings`, not in `.env`, and not in any compose service. They are read from the
process environment or from a git-ignored `.env.ingest`, so the request-serving API never
holds the writer's or a source's credentials. Nothing in `rag.api` imports this module. Of the
compose services only `worker` (spec 019 FR-006) loads `.env.ingest`.

`SourcesConfig` is the non-secret part, read from `configs/sources.yaml`.
"""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

from rag.shared.db import normalize_url
from rag.shared.settings import REPO_ROOT


class IngestSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env.ingest", extra="ignore")

    # postgresql://rag_ingest:<password>@host:5432/rag_assistant (never the owner URL).
    ingest_database_url: SecretStr
    # Spec 019: inside Docker the URL's `localhost` is the container itself, so the `worker`
    # service sets INGEST_DB_HOST=postgres. Not a secret; the password is never copied.
    ingest_db_host: str | None = None
    # Spec 020: passwords of the tenant databases' ingest logins (`rag_ingest_<slug>`), a
    # git-ignored JSON file written by scripts/tenant_db.py; only the worker mounts it.
    tenant_ingest_passwords_file: Path = REPO_ROOT / "secrets" / "tenant_ingest.json"

    def database_url(self) -> str:
        url = normalize_url(self.ingest_database_url.get_secret_value())
        if self.ingest_db_host:
            url = make_url(url).set(host=self.ingest_db_host).render_as_string(hide_password=False)
        return url


class SourceCredentials(BaseSettings):
    """Read-only source credentials (spec 008, FR-020). Each connector uses only its own."""

    model_config = SettingsConfigDict(env_file=".env.ingest", extra="ignore")

    # Path to a service-account JSON key, kept outside the repository.
    gdrive_service_account_file: Path | None = None
    onedrive_tenant_id: str | None = None
    onedrive_client_id: str | None = None
    onedrive_client_secret: SecretStr | None = None


class LocalSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    root: str
    manifest: str = "_access.yaml"


class GDriveSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    folder_id: str = ""


class OneDriveSource(BaseModel):
    """OneDrive for Business only (personal accounts are deferred, spec 008)."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    drive_id: str = ""
    folder_path: str = "/"


class Connectors(BaseModel):
    model_config = ConfigDict(extra="forbid")

    local: LocalSource
    gdrive: GDriveSource = Field(default_factory=GDriveSource)
    onedrive: OneDriveSource = Field(default_factory=OneDriveSource)


class SourcesConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connectors: Connectors

    def enabled(self) -> list[str]:
        """Enabled source names in fixed order: local, gdrive, onedrive."""
        return [
            name
            for name in ("local", "gdrive", "onedrive")
            if getattr(self.connectors, name).enabled
        ]
