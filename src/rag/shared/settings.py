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


@lru_cache
def get_settings() -> Settings:
    """The process-wide settings, loaded once."""
    return Settings()  # type: ignore[call-arg]
