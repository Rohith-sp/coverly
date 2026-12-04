import json
import logging
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from pipeline import search
from pipeline.search import QuotaExceededError
from schemas import Topic, Video

FIX = Path(__file__).parent / "fixtures"


def _topic(i: int = 0) -> Topic:
    return Topic(topic_id=f"t{i}", module="Auth", name=f"JWT {i}", position=i, required_depth=2)


def _client(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def _no_backoff(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(search, "BACKOFF_BASE_S", 0.0)


def test_build_query() -> None:
    t = _topic()
    assert search.build_query(t, "en") == "JWT 0 Auth tutorial"
    assert search.build_query(t, "both") == "JWT 0 Auth tutorial"
    assert search.build_query(t, "hi") == "JWT 0 Auth tutorial hindi"


@pytest.mark.parametrize(
    ("module", "name", "expected"),
    [
        (
            "Module 3: Advanced Authentication and Authorization",
            "JWT",
            "JWT tutorial",
        ),  # long module
        ("Sorting", "Merge Sort", "Merge Sort tutorial"),  # module adds nothing new
        ("Unit 2 - Graphs", "1.2 Introduction to BFS", "BFS Graphs tutorial"),
        ("Web", "Overview of", "Overview of Web tutorial"),  # filler-only name kept
        ("C++", "What is a pointer", "pointer C++ tutorial"),
    ],
)
def test_build_query_cleanup(module: str, name: str, expected: str) -> None:
    t = Topic(topic_id="t0", module=module, name=name, position=0, required_depth=1)
    assert search.build_query(t, "en") == expected


def _v(vid: str, duration_s: int, views: int) -> Video:
    return Video(
        id=vid,
        title=vid,
        channel_id="c",
        channel_title="C",
        duration_s=duration_s,
        views=views,
        likes=0,
        published_at=None,
        description="",
    )


def test_filter_candidates_drops_shorts_and_low_views() -> None:
    videos = {
        "good": _v("good", 600, 50_000),
        "short": _v("short", 59, 9_000_000),
        "unpop": _v("unpop", 900, 120),
    }
    out = search.filter_candidates({"t0": ["short", "unpop", "good", "nometa"]}, videos, 1000)
    assert out == {"t0": ["good"]}


def test_filter_candidates_fallback_keeps_best_few_in_search_order() -> None:
    videos = {
        "a": _v("a", 30, 5_000_000),
        "b": _v("b", 600, 10),
        "c": _v("c", 900, 500),
        "d": _v("d", 400, 200),
        "e": _v("e", 300, 50),
    }
    out = search.filter_candidates({"t0": ["a", "b", "c", "d", "e"], "t1": []}, videos, 1000)
    # long-enough first, then by views: c, d, e; Short "a" loses despite views
    assert out == {"t0": ["c", "d", "e"], "t1": []}


@pytest.mark.parametrize(
    ("iso", "secs"),
    [
        ("PT1H2M3S", 3723),
        ("P1DT2H", 93600),
        ("PT45S", 45),
        ("PT10M", 600),
        ("PT2H", 7200),
        ("P0D", 0),
        ("garbage", 0),
    ],
)
def test_parse_duration(iso: str, secs: int) -> None:
    assert search.parse_duration(iso) == secs


@pytest.mark.anyio
async def test_one_search_per_topic_and_quota() -> None:
    seen: list[httpx.Request] = []
    page = json.loads((FIX / "youtube_search_page.json").read_text())

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json=page)

    async with _client(handler) as c:
        out = await search.search_topics(c, "K", [_topic(0), _topic(1), _topic(2)], "hi", 10)
    assert len(seen) == 3
    assert out.quota_units == 300
    assert not out.quota_exceeded
    assert out.video_ids["t1"] == ["aaaaaaaaaaa", "bbbbbbbbbbb"]  # invalid id dropped
    p = seen[0].url.params
    assert "key" not in p
    assert seen[0].headers["X-Goog-Api-Key"] == "K"
    assert p["type"] == "video"
    assert p["maxResults"] == "10"
    assert p["relevanceLanguage"] == "hi"
    assert "videoCaption" not in p
    assert p["order"] == "relevance"
    assert p["safeSearch"] == "moderate"
    assert p["videoEmbeddable"] == "true"


@pytest.mark.anyio
async def test_both_language_omits_relevance_language() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json={"items": []})

    async with _client(handler) as c:
        await search.search_topic(c, "K", _topic(), "both", 5)
    assert "relevanceLanguage" not in seen[0].url.params


@pytest.mark.anyio
async def test_videos_batched_by_50() -> None:
    calls: list[int] = []

    def handler(req: httpx.Request) -> httpx.Response:
        ids = req.url.params["id"].split(",")
        calls.append(len(ids))
        return httpx.Response(200, json={"items": []})

    async with _client(handler) as c:
        out = await search.fetch_videos(
            c, "K", [f"v{i:010d}" for i in range(120)] + ["v0000000000"]
        )
    assert sorted(calls) == [20, 50, 50]
    assert out.quota_units == 3


@pytest.mark.anyio
async def test_video_mapping_and_missing_stats() -> None:
    page = json.loads((FIX / "youtube_videos_page.json").read_text())

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=page)

    async with _client(handler) as c:
        out = await search.fetch_videos(c, "K", ["vidFull0001", "vidNoStat01"])
    full, bare = out.videos
    assert (full.duration_s, full.views, full.likes) == (3723, 1500, 90)
    assert full.channel_title == "Chan One"
    assert (bare.duration_s, bare.views, bare.likes) == (45, 0, 0)


VID = "abcdefghijk"


@pytest.mark.anyio
async def test_videos_retry_on_429_then_success_counts_each_attempt() -> None:
    n = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal n
        n += 1
        if n < 3:
            return httpx.Response(429, json={})
        return httpx.Response(200, json={"items": []})

    async with _client(handler) as c:
        out = await search.fetch_videos(c, "K", [VID])
    assert n == 3 and out.quota_units == 3


@pytest.mark.anyio
async def test_videos_give_up_after_three_tries() -> None:
    n = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal n
        n += 1
        return httpx.Response(503)

    async with _client(handler) as c:
        out = await search.fetch_videos(c, "K", [VID])
    assert n == 3 and out.videos == [] and out.quota_units == 3


@pytest.mark.anyio
async def test_videos_timeout_retried() -> None:
    n = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal n
        n += 1
        if n == 1:
            raise httpx.ReadTimeout("slow", request=req)
        return httpx.Response(200, json={"items": []})

    async with _client(handler) as c:
        await search.fetch_videos(c, "K", [VID])
    assert n == 2


@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.anyio
async def test_search_single_attempt_no_retry(status: int) -> None:
    n = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal n
        n += 1
        return httpx.Response(status, json={})

    async with _client(handler) as c:
        with pytest.raises(httpx.HTTPStatusError):
            await search.search_topic(c, "K", _topic(), "en", 10)
    assert n == 1


@pytest.mark.anyio
async def test_search_timeout_not_retried() -> None:
    n = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal n
        n += 1
        raise httpx.ReadTimeout("slow", request=req)

    async with _client(handler) as c:
        with pytest.raises(httpx.ReadTimeout):
            await search.search_topic(c, "K", _topic(), "en", 10)
    assert n == 1


@pytest.mark.anyio
async def test_search_topics_http_error_is_partial_and_key_not_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    def handler(req: httpx.Request) -> httpx.Response:
        if "JWT 1" in req.url.params["q"]:
            return httpx.Response(500, json={})
        return httpx.Response(200, json={"items": [{"id": {"videoId": VID}}]})

    async with _client(handler) as c:
        out = await search.search_topics(c, "SECRETKEY", [_topic(0), _topic(1)], "en", 10)
    assert out.video_ids == {"t0": [VID]}
    assert out.quota_units == 200 and not out.quota_exceeded
    assert "SECRETKEY" not in caplog.text
    assert "HTTPStatusError status=500" in caplog.text


@pytest.mark.anyio
async def test_fetch_videos_batch_error_isolated() -> None:
    page = json.loads((FIX / "youtube_videos_page.json").read_text())

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.params["id"].startswith("x"):
            return httpx.Response(400, json={})
        return httpx.Response(200, json=page)

    ids = [f"v{i:010d}" for i in range(50)] + ["x0000000000"]
    async with _client(handler) as c:
        out = await search.fetch_videos(c, "K", ids)
    assert [v.id for v in out.videos] == ["vidFull0001", "vidNoStat01"]
    assert out.quota_units == 1  # 400 batch is not metered


@pytest.mark.anyio
async def test_invalid_video_ids_dropped() -> None:
    seen: list[str] = []
    item = {"id": "bad", "snippet": {}, "contentDetails": {}, "statistics": {}}

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.url.params["id"])
        return httpx.Response(200, json={"items": [item]})

    async with _client(handler) as c:
        out = await search.fetch_videos(c, "K", ["../evil", VID])
    assert seen == [VID] and out.videos == []


def _quota(_: httpx.Request) -> httpx.Response:
    body = {"error": {"code": 403, "errors": [{"reason": "quotaExceeded"}]}}
    return httpx.Response(403, json=body)


@pytest.mark.anyio
async def test_quota_exceeded_raises_single_call() -> None:
    async with _client(_quota) as c:
        with pytest.raises(QuotaExceededError):
            await search.search_topic(c, "K", _topic(), "en", 10)


@pytest.mark.anyio
async def test_quota_exceeded_partial_outcome() -> None:
    async with _client(_quota) as c:
        s = await search.search_topics(c, "K", [_topic(0)], "en", 10)
        v = await search.fetch_videos(c, "K", [VID])
    assert s.quota_exceeded and s.quota_units == 0 and s.video_ids == {}
    assert v.quota_exceeded and v.videos == [] and v.quota_units == 0


@pytest.mark.anyio
async def test_other_403_is_not_quota() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": {"errors": [{"reason": "forbidden"}]}})

    async with _client(handler) as c:
        with pytest.raises(httpx.HTTPStatusError):
            await search.search_topic(c, "K", _topic(), "en", 10)


@pytest.mark.anyio
@pytest.mark.parametrize("bad_key", ["", "   "])
async def test_empty_api_key_fails_fast_without_http(bad_key: str) -> None:
    called = False

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    async with _client(handler) as c:
        with pytest.raises(ValueError):
            await search.search_topics(c, bad_key, [_topic()], "en", 10)
        with pytest.raises(ValueError):
            await search.fetch_videos(c, bad_key, [VID])
    assert not called


@pytest.mark.anyio
async def test_400_key_invalid_does_not_add_quota() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"errors": [{"reason": "keyInvalid"}]}})

    async with _client(handler) as c:
        s = await search.search_topics(c, "K", [_topic(0)], "en", 10)
        v = await search.fetch_videos(c, "K", [VID])
    assert s.quota_units == 0 and s.video_ids == {} and not s.quota_exceeded
    assert v.quota_units == 0 and v.videos == [] and not v.quota_exceeded


@pytest.mark.anyio
async def test_malformed_json_and_non_dict_ids_handled_safely() -> None:
    def bad_json(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>not json</html>")

    async with _client(bad_json) as c:
        s = await search.search_topics(c, "K", [_topic(0)], "en", 10)
        v = await search.fetch_videos(c, "K", [VID])
    assert s.video_ids == {} and v.videos == []

    def weird_items(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"items": ["str-item", {"id": "not-a-dict"}, {"id": {"videoId": VID}}]},
        )

    async with _client(weird_items) as c:
        out = await search.search_topics(c, "K", [_topic(0)], "en", 10)
    assert out.video_ids == {"t0": [VID]}
    assert search.CONCURRENCY == 16


@pytest.mark.anyio
async def test_live_and_upcoming_broadcasts_dropped() -> None:
    def item(vid: str, live: str) -> dict[str, object]:
        return {
            "id": vid,
            "snippet": {"title": vid, "liveBroadcastContent": live},
            "contentDetails": {"duration": "PT10M"},
            "statistics": {"viewCount": "5000"},
        }

    page = {
        "items": [
            item("liveVideo01", "live"),
            item("upcoming001", "upcoming"),
            item("normalVid01", "none"),
        ]
    }

    async with _client(lambda req: httpx.Response(200, json=page)) as c:
        out = await search.fetch_videos(c, "K", ["liveVideo01", "upcoming001", "normalVid01"])
    assert [v.id for v in out.videos] == ["normalVid01"]
    assert out.quota_units == 1
