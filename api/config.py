"""Typed settings loaded from `api/.env` (see docs/CLAUDE.md §4)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

API_DIR = Path(__file__).resolve().parent
_SQLITE_PREFIX = "sqlite:///"
_PG_PREFIXES = ("postgresql://", "postgres://")
_LOCAL_PG_HOSTS = {"localhost", "127.0.0.1", "::1"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=API_DIR / ".env", extra="ignore")

    youtube_api_key: str = ""
    groq_api_key_1: str = ""
    groq_api_key_2: str = ""
    llm_model_large: str = ""
    llm_model_small: str = ""
    db_url: str = "sqlite:///./coverly.db"
    max_topics: int = Field(default=40, ge=1, le=40)
    daily_quota_limit: int = Field(default=10000, ge=0)
    search_results_per_topic: int = Field(default=25, ge=1, le=50)
    min_video_views: int = Field(default=1000, ge=0)
    min_topic_minutes: float = Field(default=10.0, ge=0, le=120)
    segment_window_seconds: int = Field(default=240, ge=30, le=3600)
    segment_text_max_chars: int = Field(default=1500, ge=20, le=10000)
    tag_videos_per_topic: int = Field(default=5, ge=1, le=20)
    tag_batch_size: int = Field(default=8, ge=1, le=20)
    tag_confidence_min: float = Field(default=0.6, ge=0.0, le=1.0)
    cors_origin: str = "http://localhost:3000"
    allowed_hosts: str = "*"
    enable_docs: bool = True
    rate_limit_write_rpm: int = Field(default=30, ge=1)
    rate_limit_run_rpm: int = Field(default=10, ge=1)
    supabase_url: str = ""
    supabase_jwt_secret: str = ""
    require_verified_email: bool = True
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    token_encryption_key: str = ""
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = ""
    background_loop: bool = True
    run_mode: Literal["inline", "api"] = "inline"
    worker_concurrency: int = Field(default=2, ge=1, le=16)
    max_plans_per_day: int = Field(default=3, ge=1)
    max_concurrent_runs_per_user: int = Field(default=1, ge=1)

    @field_validator("supabase_url")
    @classmethod
    def _validate_supabase_url(cls, v: str) -> str:
        cleaned = v.strip().rstrip("/")
        if cleaned and not cleaned.startswith(("https://", "http://")):
            raise ValueError("SUPABASE_URL must start with https:// or http://")
        return cleaned

    @property
    def auth_enabled(self) -> bool:
        """True when Supabase Auth JWT verification is configured."""
        return bool(self.supabase_url.strip() or self.supabase_jwt_secret.strip())

    @property
    def google_configured(self) -> bool:
        """True when the Google OAuth client and the token encryption key are all set."""
        return all(
            v.strip()
            for v in (
                self.google_client_id,
                self.google_client_secret,
                self.google_redirect_uri,
                self.token_encryption_key,
            )
        )

    @property
    def push_configured(self) -> bool:
        """True when VAPID keys and subject are set (Web Push reminders)."""
        return all(
            v.strip() for v in (self.vapid_public_key, self.vapid_private_key, self.vapid_subject)
        )

    @property
    def web_origin(self) -> str:
        """First CORS origin: where the browser is sent back after the Google OAuth callback."""
        origins = self.cors_origins
        return origins[0] if origins else "http://localhost:3000"

    @property
    def cors_origins(self) -> list[str]:
        """Normalized CORS origins (whitespace and trailing slashes stripped)."""
        return [
            cleaned for raw in self.cors_origin.split(",") if (cleaned := raw.strip().rstrip("/"))
        ]

    @property
    def groq_api_keys(self) -> list[str]:
        """Non-empty Groq keys, in rotation order."""
        return [k for k in (self.groq_api_key_1, self.groq_api_key_2) if k]

    @property
    def is_postgres(self) -> bool:
        """True when `DB_URL` targets PostgreSQL / Supabase."""
        return self.db_url.startswith(_PG_PREFIXES)

    @property
    def postgres_url(self) -> str:
        """Normalized PostgreSQL DSN; enables `sslmode=require` for remote hosts like Supabase."""
        if not self.is_postgres:
            raise ValueError("DB_URL is not a PostgreSQL URL")
        dsn = self.db_url
        if dsn.startswith("postgres://"):
            dsn = "postgresql://" + dsn.removeprefix("postgres://")
        parsed = urlparse(dsn)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        host = (parsed.hostname or "").lower()
        if host and host not in _LOCAL_PG_HOSTS and "sslmode" not in query:
            query["sslmode"] = "require"
            dsn = urlunparse(parsed._replace(query=urlencode(query)))
        return dsn

    @property
    def db_path(self) -> Path:
        """Filesystem path from a `sqlite:///` URL; relative paths resolve against `api/`."""
        if not self.db_url.startswith(_SQLITE_PREFIX):
            raise ValueError(f"DB_URL must start with {_SQLITE_PREFIX!r} for SQLite")
        path = Path(self.db_url.removeprefix(_SQLITE_PREFIX))
        return path if path.is_absolute() else API_DIR / path


@lru_cache
def get_settings() -> Settings:
    return Settings()
