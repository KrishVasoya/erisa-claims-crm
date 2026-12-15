from __future__ import annotations

from pathlib import Path
from typing import Optional

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    database_url: str = f"sqlite:///{ROOT_DIR / 'backend' / 'erisa.db'}"
    cors_origins: list[str] = ["http://localhost:3000"]
    auth_secret: Optional[SecretStr] = None  # noqa: UP045
    auth_token_minutes: int = Field(default=60, ge=1, le=1440)
    llm_base_url: str = "http://localhost:11434/v1"
    llm_model: str = "llama3.1"
    llm_api_key: str = "not-needed-for-local"


settings = Settings()
