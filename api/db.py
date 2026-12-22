"""Database connection and schema (PRD §11). Supports SQLite and PostgreSQL/Supabase."""

import sqlite3
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol, cast

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from config import get_settings

Row = dict[str, Any]  # heterogeneous SQL column values per row
IntegrityError = (sqlite3.IntegrityError, psycopg.IntegrityError)

_SCHEMA_TEMPLATE = """
CREATE TABLE IF NOT EXISTS plans (
    id TEXT PRIMARY KEY,
    user_id TEXT,
    title TEXT NOT NULL,
    raw_input TEXT NOT NULL,
    level TEXT NOT NULL,
    language TEXT NOT NULL,
    budget_minutes INTEGER,
    created_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS topics (
    id TEXT NOT NULL,
    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    module TEXT NOT NULL,
    name TEXT NOT NULL,
    position INTEGER NOT NULL,
    required_depth INTEGER NOT NULL,
    PRIMARY KEY (plan_id, id)
);

CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    quota_units INTEGER NOT NULL DEFAULT 0,
    llm_tokens INTEGER NOT NULL DEFAULT 0,
    started_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at {ts},
    claimed_by TEXT,
    heartbeat_at {ts},
    attempts INTEGER NOT NULL DEFAULT 0,
    quota_reserved INTEGER NOT NULL DEFAULT 0,
    owner_key TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_plan ON jobs(plan_id);
CREATE INDEX IF NOT EXISTS idx_jobs_started ON jobs(started_at);

CREATE TABLE IF NOT EXISTS videos (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    channel_title TEXT NOT NULL,
    duration_s INTEGER NOT NULL,
    views INTEGER NOT NULL,
    likes INTEGER NOT NULL,
    published_at {ts},
    description TEXT NOT NULL,
    has_transcript INTEGER NOT NULL DEFAULT 0,
    fetched_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS transcripts (
    video_id TEXT PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    language TEXT,
    source TEXT NOT NULL,
    text_json TEXT NOT NULL,
    fetched_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS segments (
    id TEXT PRIMARY KEY,
    video_id TEXT NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    start_s INTEGER NOT NULL,
    end_s INTEGER NOT NULL,
    text TEXT NOT NULL,
    source TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_segments_video ON segments(video_id);

CREATE TABLE IF NOT EXISTS segment_tags (
    segment_id TEXT NOT NULL REFERENCES segments(id) ON DELETE CASCADE,
    plan_id TEXT NOT NULL,
    topic_id TEXT NOT NULL,
    depth INTEGER NOT NULL,
    confidence REAL NOT NULL,
    PRIMARY KEY (segment_id, plan_id, topic_id),
    FOREIGN KEY (plan_id, topic_id) REFERENCES topics(plan_id, id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_segment_tags_plan_topic ON segment_tags(plan_id, topic_id);

CREATE TABLE IF NOT EXISTS search_cache (
    query TEXT NOT NULL,
    language TEXT NOT NULL,
    video_ids TEXT NOT NULL,
    cached_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (query, language)
);
CREATE INDEX IF NOT EXISTS idx_search_cache_cached_at ON search_cache(cached_at);

CREATE TABLE IF NOT EXISTS results (
    plan_id TEXT PRIMARY KEY REFERENCES plans(id) ON DELETE CASCADE,
    items_json TEXT NOT NULL,
    uncovered_json TEXT NOT NULL,
    total_minutes INTEGER NOT NULL,
    created_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS item_progress (
    user_key TEXT NOT NULL,
    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    item_key TEXT NOT NULL,
    status TEXT NOT NULL,
    minutes_spent INTEGER,
    note TEXT,
    position_s INTEGER,
    done_at {ts},
    updated_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_key, plan_id, item_key)
);
CREATE INDEX IF NOT EXISTS idx_item_progress_user_done ON item_progress(user_key, done_at);

CREATE TABLE IF NOT EXISTS user_calibration (
    user_key TEXT PRIMARY KEY,
    ratio REAL NOT NULL,
    samples INTEGER NOT NULL DEFAULT 0,
    updated_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS plan_schedules (
    user_key TEXT NOT NULL,
    plan_id TEXT NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
    mode TEXT NOT NULL,
    target_date TEXT,
    hours_per_week REAL,
    study_days TEXT NOT NULL,
    session_minutes INTEGER NOT NULL,
    anchor_date TEXT NOT NULL,
    updated_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_key, plan_id)
);

CREATE TABLE IF NOT EXISTS user_prefs (
    user_key TEXT PRIMARY KEY,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    window_start INTEGER NOT NULL DEFAULT 1080,
    window_end INTEGER NOT NULL DEFAULT 1320,
    quiet_start INTEGER NOT NULL DEFAULT 1380,
    quiet_end INTEGER NOT NULL DEFAULT 480,
    max_push_per_day INTEGER NOT NULL DEFAULT 3,
    sessions_day TEXT,
    sync_due_at {ts},
    updated_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_user_prefs_sync_due ON user_prefs(sync_due_at);

CREATE TABLE IF NOT EXISTS oauth_states (
    state TEXT PRIMARY KEY,
    user_key TEXT NOT NULL,
    code_verifier TEXT NOT NULL,
    expires_at {ts} NOT NULL
);

CREATE TABLE IF NOT EXISTS google_accounts (
    user_key TEXT PRIMARY KEY,
    refresh_token_enc TEXT NOT NULL,
    calendar_id TEXT,
    scope TEXT NOT NULL DEFAULT '',
    sync_status TEXT NOT NULL DEFAULT 'pending',
    sync_error TEXT,
    last_sync_at {ts},
    connected_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS study_sessions (
    user_key TEXT NOT NULL,
    session_key TEXT NOT NULL,
    plan_id TEXT NOT NULL,
    item_key TEXT NOT NULL,
    plan_title TEXT NOT NULL,
    title TEXT NOT NULL,
    url TEXT NOT NULL,
    topics TEXT NOT NULL,
    part INTEGER NOT NULL,
    parts INTEGER NOT NULL,
    start_at {ts} NOT NULL,
    end_at {ts} NOT NULL,
    remind_at {ts} NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    google_event_id TEXT,
    event_hash TEXT,
    updated_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_key, session_key)
);
CREATE INDEX IF NOT EXISTS idx_study_sessions_remind ON study_sessions(remind_at);

CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint TEXT PRIMARY KEY,
    user_key TEXT NOT NULL,
    p256dh TEXT NOT NULL,
    auth TEXT NOT NULL,
    created_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_push_subscriptions_user ON push_subscriptions(user_key);

CREATE TABLE IF NOT EXISTS push_log (
    user_key TEXT NOT NULL,
    session_key TEXT NOT NULL,
    remind_at TEXT NOT NULL,
    local_day TEXT NOT NULL,
    status TEXT NOT NULL,
    sent_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_key, session_key, remind_at)
);
CREATE INDEX IF NOT EXISTS idx_push_log_day ON push_log(user_key, local_day);
"""

_PLANS_USER_INDEX = "CREATE INDEX IF NOT EXISTS idx_plans_user ON plans(user_id);"
# Queue/ownership indexes reference columns added by migration, so they run after it.
_JOBS_QUEUE_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_jobs_queue ON jobs(status, started_at);\n"
    "CREATE INDEX IF NOT EXISTS idx_jobs_owner ON jobs(owner_key, started_at);"
)
# (column, SQLite type, Postgres type) added to pre-queue `jobs` tables.
_JOBS_QUEUE_COLUMNS = (
    ("claimed_by", "TEXT", "TEXT"),
    ("heartbeat_at", "TIMESTAMP", "TIMESTAMPTZ"),
    ("attempts", "INTEGER NOT NULL DEFAULT 0", "INTEGER NOT NULL DEFAULT 0"),
    ("quota_reserved", "INTEGER NOT NULL DEFAULT 0", "INTEGER NOT NULL DEFAULT 0"),
    ("owner_key", "TEXT", "TEXT"),
)
_PG_PARTIAL_INDEX = (
    "CREATE INDEX IF NOT EXISTS idx_jobs_active_started"
    " ON jobs(updated_at) WHERE status NOT IN ('done', 'failed');"
)
SCHEMA = _SCHEMA_TEMPLATE.format(ts="TIMESTAMP") + "\n" + _PLANS_USER_INDEX
PG_SCHEMA = (
    _SCHEMA_TEMPLATE.format(ts="TIMESTAMPTZ") + "\n" + _PLANS_USER_INDEX + "\n" + _PG_PARTIAL_INDEX
)

# Ordered, append-only migrations applied once each after the idempotent baseline schema
# (counted as version 1). Each entry: (version, SQLite statements, Postgres statements).
BASELINE_VERSION = 1
_TRANSCRIPT_TASKS_DDL = (
    "CREATE TABLE IF NOT EXISTS transcript_tasks ("
    "video_id TEXT PRIMARY KEY, languages TEXT NOT NULL,"
    " status TEXT NOT NULL DEFAULT 'queued', claimed_by TEXT, claimed_at {ts},"
    " attempts INTEGER NOT NULL DEFAULT 0, error TEXT,"
    " created_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP,"
    " updated_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP)"
)
MIGRATIONS: list[tuple[int, tuple[str, ...], tuple[str, ...]]] = [
    (
        2,
        ("ALTER TABLE results ADD COLUMN warnings_json TEXT",),
        ("ALTER TABLE results ADD COLUMN IF NOT EXISTS warnings_json TEXT",),
    ),
    (
        3,
        (
            "CREATE TABLE IF NOT EXISTS tag_cache ("
            "segment_id TEXT NOT NULL, topic_hash TEXT NOT NULL, text_hash TEXT NOT NULL,"
            " result_json TEXT NOT NULL, created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,"
            " PRIMARY KEY (segment_id, topic_hash, text_hash))",
        ),
        (
            "CREATE TABLE IF NOT EXISTS tag_cache ("
            "segment_id TEXT NOT NULL, topic_hash TEXT NOT NULL, text_hash TEXT NOT NULL,"
            " result_json TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,"
            " PRIMARY KEY (segment_id, topic_hash, text_hash))",
        ),
    ),
    (
        4,
        (
            "CREATE TABLE IF NOT EXISTS channel_index (channel_id TEXT PRIMARY KEY,"
            " handle TEXT NOT NULL UNIQUE, language TEXT NOT NULL,"
            " uploads_playlist_id TEXT NOT NULL,"
            " refreshed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)",
            "CREATE TABLE IF NOT EXISTS indexed_videos (video_id TEXT PRIMARY KEY,"
            " channel_id TEXT NOT NULL, language TEXT NOT NULL,"
            " refreshed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)",
            "CREATE INDEX IF NOT EXISTS idx_indexed_videos_lang ON indexed_videos(language)",
        ),
        (
            "CREATE TABLE IF NOT EXISTS channel_index (channel_id TEXT PRIMARY KEY,"
            " handle TEXT NOT NULL UNIQUE, language TEXT NOT NULL,"
            " uploads_playlist_id TEXT NOT NULL,"
            " refreshed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP)",
            "CREATE TABLE IF NOT EXISTS indexed_videos (video_id TEXT PRIMARY KEY,"
            " channel_id TEXT NOT NULL, language TEXT NOT NULL,"
            " refreshed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP)",
            "CREATE INDEX IF NOT EXISTS idx_indexed_videos_lang ON indexed_videos(language)",
        ),
    ),
    (
        5,
        (_TRANSCRIPT_TASKS_DDL.format(ts="TIMESTAMP"),),
        (_TRANSCRIPT_TASKS_DDL.format(ts="TIMESTAMPTZ"),),
    ),
    (
        6,  # calibration snapshot per Done, so undoing a Done can revert its EMA step
        (
            "ALTER TABLE item_progress ADD COLUMN cal_prev_ratio REAL",
            "ALTER TABLE item_progress ADD COLUMN cal_prev_samples INTEGER",
            "ALTER TABLE item_progress ADD COLUMN cal_after_ratio REAL",
        ),
        (
            "ALTER TABLE item_progress ADD COLUMN IF NOT EXISTS cal_prev_ratio REAL",
            "ALTER TABLE item_progress ADD COLUMN IF NOT EXISTS cal_prev_samples INTEGER",
            "ALTER TABLE item_progress ADD COLUMN IF NOT EXISTS cal_after_ratio REAL",
        ),
    ),
    (
        7,  # once-per-UTC-day guard for background maintenance (e.g. channel index refresh)
        (
            "CREATE TABLE IF NOT EXISTS maintenance_runs ("
            "name TEXT PRIMARY KEY, last_run_date TEXT NOT NULL)",
        ),
        (
            "CREATE TABLE IF NOT EXISTS maintenance_runs ("
            "name TEXT PRIMARY KEY, last_run_date TEXT NOT NULL)",
        ),
    ),
]
_SCHEMA_VERSION_DDL = (
    "CREATE TABLE IF NOT EXISTS schema_version ("
    "version INTEGER PRIMARY KEY, applied_at {ts} NOT NULL DEFAULT CURRENT_TIMESTAMP)"
)

_pool: ConnectionPool[psycopg.Connection[Row]] | None = None
_pool_dsn: str | None = None


class Cursor(Protocol):
    """Minimal cursor surface shared by `sqlite3.Cursor` and `psycopg.Cursor`."""

    @property
    def rowcount(self) -> int: ...

    def fetchone(self) -> Row | None: ...
    def fetchall(self) -> list[Row]: ...
    def __iter__(self) -> Iterator[Row]: ...


def _dict_row_factory(cursor: sqlite3.Cursor, values: tuple[object, ...]) -> Row:
    cols = [col[0] for col in cursor.description or ()]
    return dict(zip(cols, values, strict=True))


def translate_qmarks(sql: str) -> str:
    """Convert SQLite `?` placeholders to psycopg `%s`, ignoring `?` inside `'...'` literals."""
    out: list[str] = []
    in_quote = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_quote and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_quote = not in_quote
        elif ch == "?" and not in_quote:
            out.append("%s")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


class Connection:
    """Thin DB wrapper unifying SQLite and PostgreSQL (Supabase) connections."""

    def __init__(
        self,
        raw: sqlite3.Connection | psycopg.Connection[Row],
        *,
        is_postgres: bool,
        pool: ConnectionPool[psycopg.Connection[Row]] | None = None,
    ) -> None:
        self._raw = raw
        self.is_postgres = is_postgres
        self._pool = pool
        self._closed = False

    def execute(self, sql: str, params: Sequence[object] = ()) -> Cursor:
        if self.is_postgres:
            pg = cast(psycopg.Connection[Row], self._raw)
            return cast(Cursor, pg.execute(translate_qmarks(sql), params))
        sq = cast(sqlite3.Connection, self._raw)
        return cast(Cursor, sq.execute(sql, params))

    def executemany(self, sql: str, params_seq: Sequence[Sequence[object]]) -> None:
        if not params_seq:
            return
        if self.is_postgres:
            pg = cast(psycopg.Connection[Row], self._raw)
            with pg.cursor() as cur:
                cur.executemany(translate_qmarks(sql), params_seq)
            return
        sq = cast(sqlite3.Connection, self._raw)
        sq.executemany(sql, params_seq)

    def commit(self) -> None:
        self._raw.commit()

    def rollback(self) -> None:
        self._raw.rollback()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._pool is not None:
            pg = cast(psycopg.Connection[Row], self._raw)
            if not pg.closed:
                pg.rollback()
            self._pool.putconn(pg)
        else:
            self._raw.close()


def init_pool() -> None:
    """Open a PostgreSQL connection pool when `DB_URL` targets Postgres/Supabase."""
    global _pool, _pool_dsn
    cfg = get_settings()
    if not cfg.is_postgres:
        return
    dsn = cfg.postgres_url
    if _pool is not None and _pool_dsn == dsn:
        return
    close_pool()
    _pool = ConnectionPool(
        conninfo=dsn,
        min_size=1,
        max_size=10,
        timeout=10.0,
        max_lifetime=300.0,
        open=True,
        kwargs={"row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 10},
    )
    _pool_dsn = dsn


def close_pool() -> None:
    """Close the PostgreSQL pool if open."""
    global _pool, _pool_dsn
    if _pool is not None:
        _pool.close()
        _pool = None
        _pool_dsn = None


def _connect_sqlite(path: Path) -> Connection:
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = _dict_row_factory
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return Connection(conn, is_postgres=False)


def connect(path: Path | None = None) -> Connection:
    """Open a SQLite or PostgreSQL/Supabase connection."""
    if path is not None:
        return _connect_sqlite(path)
    cfg = get_settings()
    if cfg.is_postgres:
        dsn = cfg.postgres_url
        if _pool is not None and _pool_dsn == dsn:
            return Connection(_pool.getconn(), is_postgres=True, pool=_pool)
        pg = psycopg.connect(dsn, row_factory=dict_row, prepare_threshold=None, connect_timeout=10)
        return Connection(pg, is_postgres=True)
    return _connect_sqlite(cfg.db_path)


def init_schema(conn: Connection) -> None:
    """Create all tables and indexes idempotently."""
    if conn.is_postgres:
        conn.execute("SELECT pg_advisory_xact_lock(726381)")
        for stmt in _SCHEMA_TEMPLATE.format(ts="TIMESTAMPTZ").split(";"):
            clean = stmt.strip()
            if clean:
                conn.execute(clean)
        conn.execute("ALTER TABLE plans ADD COLUMN IF NOT EXISTS user_id TEXT")
        conn.execute(_PLANS_USER_INDEX.rstrip(";"))
        conn.execute(
            "ALTER TABLE jobs ADD COLUMN IF NOT EXISTS updated_at"
            " TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP"
        )
        conn.execute(_PG_PARTIAL_INDEX.rstrip(";"))
        for col, _sq_type, pg_type in _JOBS_QUEUE_COLUMNS:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN IF NOT EXISTS {col} {pg_type}")
        for stmt in _JOBS_QUEUE_INDEXES.split(";"):
            if stmt.strip():
                conn.execute(stmt.strip())
        _apply_migrations(conn)
        conn.commit()
        return
    sq = cast(sqlite3.Connection, conn._raw)
    sq.executescript(_SCHEMA_TEMPLATE.format(ts="TIMESTAMP"))
    plan_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(plans)").fetchall()}
    if "user_id" not in plan_cols:
        conn.execute("ALTER TABLE plans ADD COLUMN user_id TEXT")
    conn.execute(_PLANS_USER_INDEX.rstrip(";"))
    cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
    if "updated_at" not in cols:
        conn.execute("ALTER TABLE jobs ADD COLUMN updated_at TIMESTAMP")
        conn.execute(
            "UPDATE jobs SET updated_at = COALESCE(started_at, CURRENT_TIMESTAMP)"
            " WHERE updated_at IS NULL"
        )
    for col, sq_type, _pg_type in _JOBS_QUEUE_COLUMNS:
        if col not in cols:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {sq_type}")
    for stmt in _JOBS_QUEUE_INDEXES.split(";"):
        if stmt.strip():
            conn.execute(stmt.strip())
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")  # serialize concurrent upgraders
    _apply_migrations(conn)
    conn.commit()


def _apply_migrations(conn: Connection) -> None:
    """Record the baseline, then run each pending migration once (caller holds the lock)."""
    conn.execute(_SCHEMA_VERSION_DDL.format(ts="TIMESTAMPTZ" if conn.is_postgres else "TIMESTAMP"))
    rows = conn.execute("SELECT version FROM schema_version").fetchall()
    applied = {int(r["version"]) for r in rows}
    if not applied:
        conn.execute("INSERT INTO schema_version (version) VALUES (?)", (BASELINE_VERSION,))
        applied.add(BASELINE_VERSION)
    # Apply every unrecorded version (not just ones above the max), so a migration
    # merged out of order is never skipped. Each step must stay idempotent.
    for version, sqlite_sql, pg_sql in MIGRATIONS:
        if version in applied or version <= BASELINE_VERSION:
            continue
        for stmt in pg_sql if conn.is_postgres else sqlite_sql:
            try:
                conn.execute(stmt)
            except sqlite3.OperationalError as exc:
                # SQLite has no ADD COLUMN IF NOT EXISTS; a column from a re-run is fine.
                if "duplicate column name" not in str(exc):
                    raise
        conn.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))


def acquire_job_lock(conn: Connection) -> None:
    """Serialize job checks and mutations across concurrent requests/workers."""
    if conn.is_postgres:
        conn.execute("SELECT pg_advisory_xact_lock(726382)")
        return
    sq = cast(sqlite3.Connection, conn._raw)
    if not sq.in_transaction:
        conn.execute("BEGIN IMMEDIATE")


def utc_param(conn: Connection, dt: datetime) -> datetime | str:
    """Format a UTC timestamp for Postgres (`TIMESTAMPTZ`) or SQLite (`CURRENT_TIMESTAMP`)."""
    utc = dt.astimezone(UTC)
    return utc if conn.is_postgres else utc.strftime("%Y-%m-%d %H:%M:%S")


def utc_cutoff(conn: Connection, *, minutes: int = 0, days: int = 0) -> datetime | str:
    """UTC timestamp `minutes`/`days` in the past, formatted for the active backend."""
    return utc_param(conn, datetime.now(UTC) - timedelta(minutes=minutes, days=days))


def utc_today_start(conn: Connection) -> datetime | str:
    """Start of the current UTC day (00:00:00Z), formatted for the active backend."""
    now = datetime.now(UTC)
    return utc_param(conn, now.replace(hour=0, minute=0, second=0, microsecond=0))


def get_conn() -> Iterator[Connection]:
    """FastAPI dependency: one connection per request."""
    conn = connect()
    try:
        yield conn
    finally:
        conn.close()
