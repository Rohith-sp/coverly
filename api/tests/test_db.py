import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

import psycopg
import pytest
from psycopg.rows import dict_row
from pydantic import ValidationError

import db
from config import Settings, get_settings

EXPECTED = {
    "plans",
    "topics",
    "jobs",
    "videos",
    "transcripts",
    "segments",
    "segment_tags",
    "search_cache",
    "results",
    "item_progress",
    "user_calibration",
    "plan_schedules",
}


def test_schema_creates_all_tables(conn: db.Connection) -> None:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    assert EXPECTED <= {r["name"] for r in rows}


def test_wal_and_foreign_keys(conn: db.Connection) -> None:
    assert conn.execute("PRAGMA journal_mode").fetchone() == {"journal_mode": "wal"}
    assert conn.execute("PRAGMA foreign_keys").fetchone() == {"foreign_keys": 1}
    with pytest.raises(db.IntegrityError):
        conn.execute("INSERT INTO jobs(id, plan_id, status) VALUES ('j', 'missing', 'queued')")


def test_schema_is_idempotent(conn: db.Connection) -> None:
    db.init_schema(conn)


def test_translate_qmarks_preserves_string_literals() -> None:
    sql = "SELECT * FROM jobs WHERE id=? AND message='why? ''really?''' AND plan_id=?"
    assert db.translate_qmarks(sql) == (
        "SELECT * FROM jobs WHERE id=%s AND message='why? ''really?''' AND plan_id=%s"
    )


def test_postgres_url_normalization_and_ssl() -> None:
    remote = Settings(db_url="postgres://u:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres")
    assert remote.is_postgres
    assert remote.postgres_url == (
        "postgresql://u:p@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require"
    )

    local = Settings(db_url="postgresql://u:p@localhost:5432/coverly")
    assert local.postgres_url == "postgresql://u:p@localhost:5432/coverly"

    explicit = Settings(db_url="postgresql://u:p@db.example.com:5432/postgres?sslmode=verify-full")
    assert explicit.postgres_url == (
        "postgresql://u:p@db.example.com:5432/postgres?sslmode=verify-full"
    )


def test_postgres_connection_and_schema_init(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_pg = MagicMock()
    monkeypatch.setenv(
        "DB_URL", "postgresql://postgres:pw@aws-0-us-east-1.pooler.supabase.com:6543/postgres"
    )
    get_settings.cache_clear()
    try:
        monkeypatch.setattr(psycopg, "connect", lambda *_a, **_kw: fake_pg)
        c = db.connect()
        assert c.is_postgres
        assert isinstance(db.utc_param(c, datetime.now(UTC)), datetime)
        db.init_schema(c)
        assert fake_pg.execute.call_count >= len(EXPECTED)
        fake_pg.commit.assert_called_once()
        c.execute("SELECT * FROM plans WHERE id=?", ("p1",))
        fake_pg.execute.assert_called_with("SELECT * FROM plans WHERE id=%s", ("p1",))
        c.close()
        fake_pg.close.assert_called_once()
    finally:
        get_settings.cache_clear()


def test_postgres_pool_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_pg = MagicMock(closed=False)
    fake_pool = MagicMock()
    fake_pool.getconn.return_value = fake_pg
    monkeypatch.setenv(
        "DB_URL", "postgresql://postgres:pw@aws-0-us-east-1.pooler.supabase.com:6543/postgres"
    )
    get_settings.cache_clear()
    try:
        make_pool = MagicMock(return_value=fake_pool)
        monkeypatch.setattr(db, "ConnectionPool", make_pool)
        db.init_pool()
        assert "check" not in make_pool.call_args.kwargs
        captured = make_pool.call_args.kwargs
        assert captured["kwargs"] == {
            "row_factory": dict_row,
            "prepare_threshold": None,
            "connect_timeout": 10,
        }
        c = db.connect()
        assert c.is_postgres
        c.close()
        fake_pg.rollback.assert_called_once()
        fake_pool.putconn.assert_called_once_with(fake_pg)
        c.close()  # second close is a no-op
        assert fake_pool.putconn.call_count == 1
        db.close_pool()
        fake_pool.close.assert_called_once()
    finally:
        db.close_pool()
        get_settings.cache_clear()


def test_jobs_updated_at_and_legacy_migration(tmp_path: Path) -> None:
    path = tmp_path / "legacy.db"
    raw = sqlite3.connect(path)
    raw.executescript(
        """
        CREATE TABLE plans (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            raw_input TEXT NOT NULL,
            level TEXT NOT NULL,
            language TEXT NOT NULL,
            budget_minutes INTEGER,
            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE jobs (
            id TEXT PRIMARY KEY,
            plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
            status TEXT NOT NULL,
            progress INTEGER NOT NULL DEFAULT 0,
            message TEXT NOT NULL DEFAULT '',
            quota_units INTEGER NOT NULL DEFAULT 0,
            llm_tokens INTEGER NOT NULL DEFAULT 0,
            started_at TIMESTAMP NOT NULL DEFAULT '2026-01-01 00:00:00',
            finished_at TIMESTAMP
        );
        INSERT INTO plans (id, title, raw_input, level, language)
        VALUES ('p1', 'T', 'raw', 'deep', 'en');
        INSERT INTO jobs (id, plan_id, status) VALUES ('j1', 'p1', 'queued');
        """
    )
    raw.close()

    conn = db.connect(path)
    try:
        db.init_schema(conn)
        db.init_schema(conn)  # idempotent
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
        assert "updated_at" in cols
        plan_cols = {r["name"] for r in conn.execute("PRAGMA table_info(plans)").fetchall()}
        assert "user_id" in plan_cols
        idx = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_plans_user'"
        ).fetchone()
        assert idx is not None
        row = conn.execute("SELECT updated_at FROM jobs WHERE id='j1'").fetchone()
        assert row is not None and row["updated_at"] == "2026-01-01 00:00:00"
    finally:
        conn.close()


def test_postgres_schema_advisory_lock_and_partial_index(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_pg = MagicMock()
    monkeypatch.setenv("DB_URL", "postgresql://postgres:pw@localhost:5432/coverly")
    get_settings.cache_clear()
    try:
        monkeypatch.setattr(psycopg, "connect", lambda *_a, **_kw: fake_pg)
        c = db.connect()
        db.init_schema(c)
        sqls = [call.args[0] for call in fake_pg.execute.call_args_list]
        assert sqls[0] == "SELECT pg_advisory_xact_lock(726381)"
        assert any("ALTER TABLE plans ADD COLUMN IF NOT EXISTS user_id" in s for s in sqls)
        assert any("idx_plans_user" in s for s in sqls)
        assert any("ALTER TABLE jobs ADD COLUMN IF NOT EXISTS updated_at" in s for s in sqls)
        assert any("idx_jobs_active_started" in s for s in sqls)
        c.close()
    finally:
        get_settings.cache_clear()


def test_acquire_job_lock_sqlite_and_postgres() -> None:
    c = db.connect(Path(":memory:"))
    try:
        sq = c._raw
        assert isinstance(sq, sqlite3.Connection)
        assert not sq.in_transaction
        db.acquire_job_lock(c)
        assert sq.in_transaction
        db.acquire_job_lock(c)  # safe no-op when already in transaction
        c.rollback()
    finally:
        c.close()

    fake_pg = MagicMock()
    pg_conn = db.Connection(fake_pg, is_postgres=True)
    db.acquire_job_lock(pg_conn)
    fake_pg.execute.assert_called_once_with("SELECT pg_advisory_xact_lock(726382)", ())


def test_settings_errors_redact_credentials_and_parse_cors_and_bounds() -> None:
    secret_pg = Settings(db_url="sqlite:///./secret.db")
    with pytest.raises(ValueError) as exc1:
        _ = secret_pg.postgres_url
    assert "secret.db" not in str(exc1.value)

    secret_sqlite = Settings(db_url="postgresql://user:supersecret@db.example.com:5432/prod")
    with pytest.raises(ValueError) as exc2:
        _ = secret_sqlite.db_path
    assert "supersecret" not in str(exc2.value)
    assert "db.example.com" not in str(exc2.value)

    cfg = Settings(cors_origin=" http://localhost:3000/ , , https://app.example.com/// ")
    assert cfg.cors_origins == ["http://localhost:3000", "https://app.example.com"]

    with pytest.raises(ValidationError):
        Settings(max_topics=41)
    with pytest.raises(ValidationError):
        Settings(tag_confidence_min=1.5)


def _versions(conn: db.Connection) -> list[int]:
    rows = conn.execute("SELECT version FROM schema_version ORDER BY version").fetchall()
    return [r["version"] for r in rows]


def _result_cols(conn: db.Connection) -> set[str]:
    return {str(r["name"]) for r in conn.execute("PRAGMA table_info(results)").fetchall()}


def test_fresh_db_records_all_migrations(conn: db.Connection) -> None:
    assert _versions(conn) == [1, *[v for v, _s, _p in db.MIGRATIONS]]
    assert "warnings_json" in _result_cols(conn)


def test_migrations_applied_once(conn: db.Connection) -> None:
    db.init_schema(conn)
    db.init_schema(conn)
    assert _versions(conn) == [1, *[v for v, _s, _p in db.MIGRATIONS]]


def test_upgrade_from_baseline(tmp_path: Path) -> None:
    c = db.connect(tmp_path / "old.db")
    db.init_schema(c)
    c.execute("ALTER TABLE results DROP COLUMN warnings_json")
    c.execute("DELETE FROM schema_version WHERE version > 1")
    c.commit()
    assert "warnings_json" not in _result_cols(c)
    db.init_schema(c)
    assert "warnings_json" in _result_cols(c)
    assert _versions(c)[0] == 1 and len(_versions(c)) == 1 + len(db.MIGRATIONS)
    c.close()


def test_upgrade_from_pre_versioning_db(tmp_path: Path) -> None:
    c = db.connect(tmp_path / "legacy.db")
    db.init_schema(c)
    c.execute("DROP TABLE schema_version")
    c.execute("ALTER TABLE results DROP COLUMN warnings_json")
    c.commit()
    db.init_schema(c)
    assert "warnings_json" in _result_cols(c)
    assert _versions(c)[0] == 1
    c.close()
