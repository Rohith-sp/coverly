import json
from pathlib import Path

import httpx
import pytest

import db
from pipeline import channels, search
from schemas import Topic

CH = "UC" + "a" * 22


def _vid(i: int) -> str:
    return f"vid{i:08d}"[:11]


def _topic(name: str, i: int = 0) -> Topic:
    return Topic(topic_id=f"t{i}", module="Algo", name=name, position=i, required_depth=2)


@pytest.fixture
def conn(db_path: Path) -> db.Connection:
    c = db.connect()
    db.init_schema(c)
    return c


def _seed(conn: db.Connection, i: int, title: str, lang: str = "en", views: int = 5000) -> None:
    conn.execute(
        "INSERT INTO videos (id, title, channel_id, channel_title, duration_s, views, likes,"
        " published_at, description, has_transcript) VALUES (?,?,?,?,?,?,?,?,?,0)",
        (_vid(i), title, CH, "Chan", 600, views, 10, None, "learn " + title),
    )
    conn.execute(
        "INSERT INTO indexed_videos (video_id, channel_id, language) VALUES (?,?,?)",
        (_vid(i), CH, lang),
    )
    conn.commit()


def test_bm25_ranks_relevant_first(conn: db.Connection) -> None:
    _seed(conn, 1, "Binary search explained")
    _seed(conn, 2, "Cooking pasta")
    _seed(conn, 3, "Binary search tree insertion")
    res = channels.local_search(
        conn, [_topic("Binary search")], "en", min_hits=1, min_score=0.1, max_results=10
    )
    ids = res.ids_by_topic["t0"]
    assert ids[0] == _vid(1) and _vid(2) not in ids


def test_threshold_falls_back(conn: db.Connection) -> None:
    for i in range(3):
        _seed(conn, i, f"Binary search {i}")
    res = channels.local_search(
        conn, [_topic("Binary search")], "en", min_hits=5, min_score=0.1, max_results=10
    )
    assert res.ids_by_topic == {} and res.searched == 1 and res.units_saved == 0
    res = channels.local_search(
        conn, [_topic("Binary search")], "en", min_hits=3, min_score=0.1, max_results=10
    )
    assert res.units_saved == search.SEARCH_COST


def test_language_and_filters(conn: db.Connection) -> None:
    _seed(conn, 1, "Binary search", "hi")
    _seed(conn, 2, "Binary search low views", "en", views=10)
    t = [_topic("Binary search")]
    kw: dict[str, int] = {"min_hits": 1, "max_results": 10}
    assert channels.local_search(conn, t, "en", min_score=0.1, **kw).ids_by_topic == {}
    assert channels.local_search(conn, t, "hi", min_score=0.1, **kw).ids_by_topic["t0"] == [_vid(1)]
    assert channels.local_search(conn, t, "both", min_score=0.1, **kw).ids_by_topic["t0"] == [
        _vid(1)
    ]


def test_empty_index_is_harmless(conn: db.Connection) -> None:
    res = channels.local_search(conn, [_topic("x")], "en", min_hits=1, min_score=0.1, max_results=5)
    assert res.ids_by_topic == {} and res.searched == 1


def test_tokenize_devanagari() -> None:
    assert "बाइनरी" in channels.tokenize("बाइनरी सर्च")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_refresh_stops_at_known_and_counts_units(
    conn: db.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(search, "BACKOFF_BASE_S", 0)
    _seed(conn, 5, "old video")  # already indexed
    pages = {
        None: ([_vid(1), _vid(2)], "p2"),
        "p2": ([_vid(3), _vid(5)], "p3"),  # known id -> must not request p3
        "p3": ([_vid(9)], None),
    }
    calls: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        path = req.url.path.rsplit("/", 1)[-1]
        calls.append(path)
        q = req.url.params
        if path == "channels":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {"id": CH, "contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}
                    ]
                },
            )
        if path == "playlistItems":
            ids, nxt = pages[q.get("pageToken")]
            body: dict[str, object] = {"items": [{"contentDetails": {"videoId": v}} for v in ids]}
            if nxt:
                body["nextPageToken"] = nxt
            return httpx.Response(200, json=body)
        ids = q["id"].split(",")
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "id": v,
                        "snippet": {
                            "title": f"t {v}",
                            "channelId": CH,
                            "channelTitle": "C",
                            "description": "d",
                            "publishedAt": "2024-01-01T00:00:00Z",
                        },
                        "contentDetails": {"duration": "PT10M"},
                        "statistics": {"viewCount": "5000", "likeCount": "5"},
                    }
                    for v in ids
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        stats = await channels.refresh(client, "k", conn, [("@x", "en")], 20)
    assert calls.count("playlistItems") == 2
    assert stats.new_videos == 3  # 1,2,3
    assert stats.units == 4  # channels.list 1 + playlistItems 2 + videos.list 1
    n = conn.execute("SELECT COUNT(*) AS n FROM indexed_videos").fetchone()
    assert n is not None and n["n"] == 4


def test_channels_file_valid() -> None:
    data = json.loads(channels.CHANNELS_FILE.read_text())
    handles = channels.load_handles()
    assert len(data["en"]) >= 30 and len(data["hi"]) >= 10
    assert all(h.startswith("@") for h, _ in handles)


def test_claim_daily_run_once_per_utc_day(conn: db.Connection) -> None:
    from datetime import date

    from pipeline.channels import claim_daily_run

    d1, d2 = date(2026, 1, 1), date(2026, 1, 2)
    assert claim_daily_run(conn, "x", d1) is True
    assert claim_daily_run(conn, "x", d1) is False
    assert claim_daily_run(conn, "y", d1) is True  # independent per name
    assert claim_daily_run(conn, "x", date(2025, 12, 31)) is False  # never goes backwards
    assert claim_daily_run(conn, "x", d2) is True


@pytest.mark.anyio
async def test_maybe_daily_refresh_guards(db_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import UTC, datetime

    from config import get_settings
    from pipeline import channels

    calls: list[int] = []

    async def fake_refresh(*_a: object, **_k: object) -> channels.RefreshStats:
        calls.append(1)
        return channels.RefreshStats()

    monkeypatch.setattr(channels, "refresh", fake_refresh)
    monkeypatch.setattr(channels, "load_handles", lambda *_a, **_k: [])
    c = db.connect(db_path)
    db.init_schema(c)
    c.close()
    cfg = get_settings()
    monkeypatch.setattr(cfg, "youtube_api_key", "k")
    monkeypatch.setattr(cfg, "channel_index_enabled", True)
    monkeypatch.setattr(cfg, "channel_index_refresh_hour_utc", 3)
    async with httpx.AsyncClient() as http:
        early = datetime(2026, 1, 1, 2, 0, tzinfo=UTC)
        assert await channels.maybe_daily_refresh(http, early) is False
        t = datetime(2026, 1, 1, 3, 30, tzinfo=UTC)
        assert await channels.maybe_daily_refresh(http, t) is True
        assert await channels.maybe_daily_refresh(http, t) is False
        assert await channels.maybe_daily_refresh(http, t.replace(day=2)) is True
        monkeypatch.setattr(cfg, "channel_index_enabled", False)
        assert await channels.maybe_daily_refresh(http, t.replace(day=3)) is False
    assert len(calls) == 2
