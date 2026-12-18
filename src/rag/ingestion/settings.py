"""Settings for the ingestion process only (spec 002, FR-066).

The `rag_ingest` database URL lives here and nowhere else: not in `rag.shared.Settings`,
not in `.env`, and not in any compose service. It is read from the process environment or
from a git-ignored `.env.ingest`, so the request-serving API never holds the writer's
credentials. Nothing in `rag.api` imports this module.
"""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class IngestSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env.ingest", extra="ignore")

    # postgresql://rag_ingest:<password>@host:5432/rag_assistant (never the owner URL).
    ingest_database_url: SecretStr
