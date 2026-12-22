"""Typed settings loaded from `api/.env` (see docs/CLAUDE.md §4)."""

import ipaddress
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
    env: Literal["development", "production"] = "development"
    require_auth: bool = False
    trusted_proxies: str = ""
    transcript_proxy_url: str = ""

    @field_validator("supabase_url")
    @classmethod
    def _validate_supabase_url(cls, v: str) -> str:
        cleaned = v.strip().rstrip("/")
        if cleaned and not cleaned.startswith(("https://", "http://")):
            raise ValueError("SUPABASE_URL must start with https:// or http://")
        return cleaned

    @field_validator("trusted_proxies")
    @classmethod
    def _validate_trusted_proxies(cls, v: str) -> str:
        for part in v.split(","):
            if part.strip():
                ipaddress.ip_network(part.strip(), strict=False)
        return v

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def auth_required(self) -> bool:
        """True when protected routes must reject anonymous callers."""
        return self.require_auth or self.is_production

    @property
    def auth_enabled(self) -> bool:
        """True when Supabase Auth JWT verification is configured."""
        return bool(self.supabase_url.strip() or self.supabase_jwt_secret.strip())

    @property
    def docs_enabled(self) -> bool:
        return self.enable_docs and not self.is_production

    @property
    def trusted_proxy_networks(
        self,
    ) -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
        return [
            ipaddress.ip_network(p.strip(), strict=False)
            for p in self.trusted_proxies.split(",")
            if p.strip()
        ]

    def startup_problems(self) -> list[str]:
        """Config errors that must stop the API from starting (empty when fine)."""
        problems: list[str] = []
        if self.auth_required and not self.auth_enabled:
            problems.append("REQUIRE_AUTH needs SUPABASE_URL or SUPABASE_JWT_SECRET")
        if self.is_production:
            hosts = [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]
            if not hosts or "*" in hosts:
                problems.append("ENV=production needs explicit ALLOWED_HOSTS (no '*')")
            origins = self.cors_origins
            if not origins or "*" in origins or all("localhost" in o for o in origins):
                problems.append("ENV=production needs explicit CORS_ORIGIN (no '*', not localhost)")
        return problems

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
