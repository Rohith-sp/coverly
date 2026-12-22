"""Curated channel index: refresh uploads cheaply, search them locally before `search.list`.

`playlistItems.list` costs 1 unit per 50 videos (vs 100 for `search.list`). Metadata lands in
the shared `videos` table; `indexed_videos` only records which videos came from the index.
CLI: `python -m pipeline.channels refresh [--max-pages N]`.
"""

import argparse
import asyncio
import json
import logging
import math
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import NamedTuple

import httpx

import db
from config import get_settings
from pipeline import search
from pipeline.search import JSON, QuotaExceededError
from schemas import Language, Topic, Video

log = logging.getLogger(__name__)

CHANNELS_FILE = Path(__file__).resolve().parent.parent / "data" / "channels.json"
LIST_COST = 1  # channels.list and playlistItems.list
PAGE_SIZE = 50
DESC_CHARS = 1000  # description text used for ranking
BM25_K1 = 1.5
BM25_B = 0.75
TITLE_BOOST = 2  # title tokens counted this many times
_STOP = frozenset(
    "a an the of and or in on to for with is are what how why using use from by at as it".split()
)


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens; keeps Devanagari combining marks inside words."""
    out: list[str] = []
    cur: list[str] = []
    for ch in text.lower():
        if ch.isalnum() or unicodedata.category(ch).startswith("M"):
            cur.append(ch)
        elif cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return [t for t in out if t not in _STOP and len(t) > 1]


class Doc(NamedTuple):
    video_id: str
    tokens: list[str]
    views: int
    duration_s: int


class Bm25:
    """Stdlib BM25 over a fixed document set."""

    def __init__(self, docs: list[Doc]) -> None:
        self.docs = docs
        self.tf = [Counter(d.tokens) for d in docs]
        self.avg = (sum(len(d.tokens) for d in docs) / len(docs)) if docs else 0.0
        df: Counter[str] = Counter()
        for c in self.tf:
            df.update(c.keys())
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[tuple[float, Doc]]:
        terms = [t for t in dict.fromkeys(query) if t in self.idf]
        out: list[tuple[float, Doc]] = []
        for doc, tf in zip(self.docs, self.tf, strict=True):
            s = 0.0
            norm = 1 - BM25_B + BM25_B * len(doc.tokens) / (self.avg or 1.0)
            for t in terms:
                f = tf.get(t, 0)
                if f:
                    s += self.idf[t] * f * (BM25_K1 + 1) / (f + BM25_K1 * norm)
            if s > 0:
                out.append((s, doc))
        out.sort(key=lambda p: (-p[0], -p[1].views, p[1].video_id))
        return out


def load_docs(conn: db.Connection, language: Language) -> list[Doc]:
    """Indexed videos in `language` ("both" = all) that pass the duration/views filters."""
    cfg = get_settings()
    sql = (
        "SELECT v.id, v.title, v.description, v.views, v.duration_s FROM indexed_videos i"
        " JOIN videos v ON v.id = i.video_id WHERE v.duration_s >= ? AND v.views >= ?"
    )
    params: list[object] = [search.MIN_DURATION_S, cfg.min_video_views]
    if language != "both":
        sql += " AND i.language = ?"
        params.append(language)
    docs: list[Doc] = []
    for r in conn.execute(sql, tuple(params)).fetchall():
        toks = tokenize(str(r["title"])) * TITLE_BOOST + tokenize(
            str(r["description"])[:DESC_CHARS]
        )
        docs.append(Doc(str(r["id"]), toks, int(r["views"]), int(r["duration_s"])))
    return docs


def topic_query(topic: Topic) -> list[str]:
    return tokenize(f"{topic.name} {topic.module}")


class LocalResult(NamedTuple):
    ids_by_topic: dict[str, list[str]]  # only topics served locally
    searched: int  # topics that still need search.list
    units_saved: int


def local_search(
    conn: db.Connection,
    topics: list[Topic],
    language: Language,
    *,
    min_hits: int,
    min_score: float,
    max_results: int,
) -> LocalResult:
    """Serve a topic locally when >= `min_hits` videos score >= `min_score`. Pure DB reads."""
    docs = load_docs(conn, language)
    if not docs:
        return LocalResult({}, len(topics), 0)
    index = Bm25(docs)
    served: dict[str, list[str]] = {}
    for t in topics:
        hits = [d for s, d in index.scores(topic_query(t)) if s >= min_score]
        if len(hits) >= min_hits:
            served[t.topic_id] = [d.video_id for d in hits[:max_results]]
    return LocalResult(served, len(topics) - len(served), len(served) * search.SEARCH_COST)


# ---------------------------------------------------------------- refresh


@dataclass
class RefreshStats:
    units: int = 0
    channels: int = 0
    new_videos: int = 0
    unresolved: list[str] = field(default_factory=list)
    quota_exceeded: bool = False


def load_handles(path: Path = CHANNELS_FILE) -> list[tuple[str, str]]:
    """(handle, language) pairs from the curated file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return [
        (str(e["handle"]), lang)
        for lang in ("en", "hi")
        for e in data.get(lang, [])
        if isinstance(e, dict) and "handle" in e
    ]


def _first(data: JSON, key: str = "items") -> JSON | None:
    items = data.get(key)
    if isinstance(items, list) and items and isinstance(items[0], dict):
        return items[0]
    return None


async def resolve_handle(
    client: httpx.AsyncClient, key: str, handle: str, meter: search._Meter
) -> tuple[str, str] | None:
    """(channel_id, uploads_playlist_id) for a handle, or None. 1 unit."""
    params: dict[str, str | int] = {"part": "contentDetails,snippet", "forHandle": handle}
    data = await search._get(
        client, "channels", params, key, tries=search.MAX_TRIES, cost=LIST_COST, meter=meter
    )
    item = _first(data)
    if item is None:
        return None
    cid = item.get("id")
    details = item.get("contentDetails")
    related = details.get("relatedPlaylists") if isinstance(details, dict) else None
    uploads = related.get("uploads") if isinstance(related, dict) else None
    if isinstance(cid, str) and isinstance(uploads, str):
        return cid, uploads
    return None


async def _page_uploads(
    client: httpx.AsyncClient,
    key: str,
    playlist_id: str,
    known: set[str],
    max_pages: int,
    meter: search._Meter,
) -> list[str]:
    """New video ids, newest first. Stops at the first page that contains a known id."""
    new: list[str] = []
    token: str | None = None
    for _ in range(max_pages):
        params: dict[str, str | int] = {
            "part": "contentDetails",
            "playlistId": playlist_id,
            "maxResults": PAGE_SIZE,
        }
        if token:
            params["pageToken"] = token
        data = await search._get(
            client,
            "playlistItems",
            params,
            key,
            tries=search.MAX_TRIES,
            cost=LIST_COST,
            meter=meter,
        )
        items = data.get("items")
        hit_known = False
        for it in items if isinstance(items, list) else []:
            details = it.get("contentDetails") if isinstance(it, dict) else None
            vid = details.get("videoId") if isinstance(details, dict) else None
            if not search._valid_id(vid):
                continue
            if vid in known:
                hit_known = True
            else:
                new.append(vid)
        nxt = data.get("nextPageToken")
        token = nxt if isinstance(nxt, str) else None
        if hit_known or token is None:
            break
    return list(dict.fromkeys(new))


def _store(conn: db.Connection, videos: list[Video], language: str) -> None:
    for v in videos:
        conn.execute(
            "INSERT INTO videos (id, title, channel_id, channel_title, duration_s, views, likes,"
            " published_at, description, has_transcript) VALUES (?,?,?,?,?,?,?,?,?,0)"
            " ON CONFLICT (id) DO NOTHING",
            (
                v.id,
                v.title,
                v.channel_id,
                v.channel_title,
                v.duration_s,
                v.views,
                v.likes,
                v.published_at or None,
                v.description,
            ),
        )
        conn.execute(
            "INSERT INTO indexed_videos (video_id, channel_id, language) VALUES (?,?,?)"
            " ON CONFLICT (video_id) DO NOTHING",
            (v.id, v.channel_id, language),
        )
    conn.commit()


async def refresh(
    client: httpx.AsyncClient,
    key: str,
    conn: db.Connection,
    handles: list[tuple[str, str]],
    max_pages: int,
) -> RefreshStats:
    """Resolve new handles, page uploads incrementally, fetch metadata. Logs quota units."""
    stats = RefreshStats()
    meter = search._Meter()
    known = {str(r["video_id"]) for r in conn.execute("SELECT video_id FROM indexed_videos")}
    try:
        for handle, lang in handles:
            row = conn.execute(
                "SELECT channel_id, uploads_playlist_id FROM channel_index WHERE handle = ?",
                (handle,),
            ).fetchone()
            if row is None:
                try:
                    res = await resolve_handle(client, key, handle, meter)
                except httpx.HTTPError as exc:
                    log.warning("stage=channels handle=%s resolve failed: %s", handle, exc)
                    res = None
                if res is None:
                    log.warning("stage=channels handle=%s unresolved, skipped", handle)
                    stats.unresolved.append(handle)
                    continue
                conn.execute(
                    "INSERT INTO channel_index (channel_id, handle, language, uploads_playlist_id)"
                    " VALUES (?,?,?,?) ON CONFLICT (channel_id) DO NOTHING",
                    (res[0], handle, lang, res[1]),
                )
                conn.commit()
                playlist = res[1]
            else:
                playlist = str(row["uploads_playlist_id"])
            try:
                ids = await _page_uploads(client, key, playlist, known, max_pages, meter)
                for i in range(0, len(ids), search.VIDEOS_BATCH):
                    vids = await search._fetch_videos_batch(
                        client, key, ids[i : i + search.VIDEOS_BATCH], meter
                    )
                    _store(conn, vids, lang)
                    known.update(v.id for v in vids)
                    stats.new_videos += len(vids)
                stats.channels += 1
            except httpx.HTTPError as exc:
                log.warning("stage=channels handle=%s refresh failed: %s", handle, exc)
    except QuotaExceededError:
        stats.quota_exceeded = True
        log.error("stage=channels quota exceeded")
    stats.units = meter.units
    log.info(
        "stage=channels refreshed=%d new_videos=%d unresolved=%d units=%d",
        stats.channels,
        stats.new_videos,
        len(stats.unresolved),
        stats.units,
    )
    return stats


def claim_daily_run(conn: db.Connection, name: str, today: date) -> bool:
    """Atomically claim `name` for the UTC date `today`; True for exactly one caller per day."""
    cur = conn.execute(
        "INSERT INTO maintenance_runs (name, last_run_date) VALUES (?, ?)"
        " ON CONFLICT (name) DO UPDATE SET last_run_date = excluded.last_run_date"
        " WHERE maintenance_runs.last_run_date < excluded.last_run_date",
        (name, today.isoformat()),
    )
    conn.commit()
    return cur.rowcount == 1


async def maybe_daily_refresh(http: httpx.AsyncClient, now: datetime | None = None) -> bool:
    """Run the index refresh at most once per UTC day, from CHANNEL_INDEX_REFRESH_HOUR_UTC on.

    Call only from the leader. Claimed before running, so a crash is not retried the same day
    (YouTube quota is scarce). Returns True if a refresh ran.
    """
    cfg = get_settings()
    now = now or datetime.now(UTC)
    if (
        not cfg.channel_index_enabled
        or not cfg.youtube_api_key
        or now.hour < cfg.channel_index_refresh_hour_utc
    ):
        return False

    def _claim() -> bool:
        conn = db.connect()
        try:
            return claim_daily_run(conn, "channel_index_refresh", now.date())
        finally:
            conn.close()

    if not await asyncio.to_thread(_claim):
        return False

    def _open() -> db.Connection:
        return db.connect()

    conn = await asyncio.to_thread(_open)
    try:
        await refresh(http, cfg.youtube_api_key, conn, load_handles(), cfg.channel_index_max_pages)
    except (httpx.HTTPError, OSError, ValueError):
        log.exception("stage=channels daily refresh failed")
        return False
    finally:
        conn.close()
    return True


async def _cli(max_pages: int) -> RefreshStats:
    cfg = get_settings()
    conn = db.connect()
    try:
        db.init_schema(conn)
        async with httpx.AsyncClient() as client:
            return await refresh(client, cfg.youtube_api_key, conn, load_handles(), max_pages)
    finally:
        conn.close()


def main() -> None:
    p = argparse.ArgumentParser(prog="pipeline.channels")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("refresh", help="refresh the curated channel index")
    r.add_argument("--max-pages", type=int, default=get_settings().channel_index_max_pages)
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO)
    stats = asyncio.run(_cli(args.max_pages))
    log.info("done units=%d new_videos=%d", stats.units, stats.new_videos)


if __name__ == "__main__":
    main()
