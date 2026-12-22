import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import auth
import db
from config import get_settings


@pytest.fixture(autouse=True)
def _reset_limits(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("SUPABASE_URL", "")
    monkeypatch.setenv("SUPABASE_JWT_SECRET", "")
    monkeypatch.setenv("RUN_MODE", "api")  # tests drain the queue explicitly via worker.run_pending
    get_settings.cache_clear()
    auth.reset_jwks_cache()
    main_mod = sys.modules.get("main")
    if main_mod is not None:
        main_mod.reset_rate_limiter()
    yield
    get_settings.cache_clear()
    auth.reset_jwks_cache()
    main_mod = sys.modules.get("main")
    if main_mod is not None:
        main_mod.reset_rate_limiter()


@pytest.fixture
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Point the app at a fresh temp DB."""
    path = tmp_path / "test.db"
    monkeypatch.setenv("DB_URL", f"sqlite:///{path}")
    get_settings.cache_clear()
    yield path
    get_settings.cache_clear()


@pytest.fixture
def conn(db_path: Path) -> Iterator[db.Connection]:
    c = db.connect(db_path)
    db.init_schema(c)
    yield c
    c.close()


@pytest.fixture
def client(db_path: Path) -> Iterator[TestClient]:
    from main import app, reset_rate_limiter

    reset_rate_limiter()
    with TestClient(app) as c:
        yield c
    reset_rate_limiter()
