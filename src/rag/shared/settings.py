"""Application settings, read from environment variables and `.env`."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DataMode = Literal["synthetic", "real"]

REPO_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    redis_url: str
    # HS256 needs at least 256 bits of key material.
    jwt_secret: SecretStr = Field(min_length=32)
    jwt_ttl_minutes: int = Field(default=15, gt=0, le=60)
    data_mode: DataMode = "synthetic"
    models_config: Path = REPO_ROOT / "configs" / "models.yaml"
    model_gateway_config: Path = REPO_ROOT / "configs" / "model_gateway.yaml"
    rag_config: Path = REPO_ROOT / "configs" / "rag_config.yaml"
    guardrail_config: Path = REPO_ROOT / "configs" / "guardrail.yaml"
    # Browser origins allowed to call the API cross-origin, comma-separated (spec 003 FR-050):
    # the full-page website and the page that hosts the widget.
    widget_origin: str = "http://localhost:5173,http://localhost:5174"
    # Provider keys for LiteLLM (spec 003). LiteLLM reads them from the process
    # environment; these let a `.env` file supply them when uvicorn runs outside compose.
    # Never logged.
    gemini_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    mistral_api_key: SecretStr | None = None
    nvidia_nim_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    # Telegram channel (spec 006). Secrets are never logged.
    telegram_bot_token: SecretStr | None = None
    telegram_webhook_secret: SecretStr | None = None
    # Shared secret the bot sends to POST /auth/telegram/redeem; that route exists only if set.
    telegram_bot_secret: SecretStr | None = None
    # The bot's username without "@", used to build the "Connect Telegram" link (t.me/<name>).
    telegram_bot_username: str | None = None
    # How long one Telegram link lasts, fixed from the moment it is made (spec 006 FR-019).
    telegram_link_hours: int = Field(default=24, gt=0, le=24)
    # Where the Telegram bot reaches the API (the bot calls /chat over HTTP).
    api_base_url: str = "http://localhost:8000"
    # Single sign-on (spec 016). Password sign-in stays on for dev, tests and evals; production
    # sets AUTH_PASSWORD_LOGIN=false so only SSO is offered.
    auth_password_login: bool = True
    oidc_client_id: str = "build-crew"
    # The bundled Keycloak as browsers see it (the issuer prefix) and as the API reaches it
    # inside Docker (for the signing keys).
    keycloak_public_url: str = "https://192.168.1.11/kc"
    keycloak_internal_url: str = "http://keycloak:8080/kc"
    # The gateway's public address (spec 017): used in the widget embed snippet.
    public_url: str = "https://192.168.1.11"
    # Spec 020: passwords of the tenant databases' app logins (`rag_app_<slug>`), a git-ignored
    # JSON file `{"<slug>": "<password>"}` written by scripts/tenant_db.py. Missing = one database.
    tenant_db_passwords_file: Path = REPO_ROOT / "secrets" / "tenant_app.json"


@lru_cache
def get_settings() -> Settings:
    """The process-wide settings, loaded once."""
    return Settings()  # type: ignore[call-arg]
