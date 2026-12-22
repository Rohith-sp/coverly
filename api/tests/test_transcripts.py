import asyncio
import time
from types import SimpleNamespace

import pytest
import requests
from requests.adapters import HTTPAdapter
from youtube_transcript_api._errors import (
    IpBlocked,
    NoTranscriptFound,
    RequestBlocked,
    TranscriptsDisabled,
)

from pipeline import transcripts
from pipeline.transcripts import fetch_transcript, languages_for, parse_chapters


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def test_languages_for() -> None:
    assert languages_for("en") == ["en"]
    assert languages_for("hi") == ["hi"]
    assert languages_for("both") == ["en", "hi"]


def test_chapters_valid() -> None:
    desc = "Intro text\n00:00 Intro\n02:30 - Tokens\n1:02:03 Refresh flow\nthanks"
    assert parse_chapters(desc, 4000) == [
        (0, 150, "Intro"),
        (150, 3723, "Tokens"),
        (3723, 4000, "Refresh flow"),
    ]


def test_chapters_must_start_at_zero() -> None:
    assert parse_chapters("00:10 A\n01:00 B", 300) == []


def test_chapters_single_line() -> None:
    assert parse_chapters("00:00 Only", 300) == []


def test_chapters_non_increasing() -> None:
    # Trailing promo/smaller timestamp should not discard the valid monotonic prefix.
    assert parse_chapters("00:00 A\n02:00 B\n01:00 C", 300) == [
        (0, 120, "A"),
        (120, 300, "B"),
    ]
    # Duplicate 0:00 with no monotonic pair returns [].
    assert parse_chapters("00:00 A\n00:00 B", 300) == []
    # Leading highlight timestamp before the real 0:00 chapter block is ignored.
    assert parse_chapters("01:30 Clip\n00:00 A\n02:00 B\n00:30 Promo", 300) == [
        (0, 120, "A"),
        (120, 300, "B"),
    ]


_Langs = list[str]


class _Snippet(SimpleNamespace):
    pass


class _Found:
    def __init__(self, generated: bool) -> None:
        self.is_generated = generated

    def fetch(self) -> SimpleNamespace:
        return SimpleNamespace(
            language_code="en",
            is_generated=self.is_generated,
            snippets=[
                _Snippet(text=" hello ", start=0.0, duration=2.0),
                _Snippet(text="  ", start=2.0, duration=1.0),
                _Snippet(text="world.", start=3.0, duration=2.0),
            ],
        )


def _no_found() -> NoTranscriptFound:
    return NoTranscriptFound("v", ["en"], None)


VID = "validVid001"


class _FakeApi:
    manual = False
    auto = False
    disabled = False
    last_http_client: object = None
    last_proxy_config: object = None
    raises: Exception | None = None

    def __init__(self, proxy_config: object = None, http_client: object = None) -> None:
        type(self).last_http_client = http_client
        type(self).last_proxy_config = proxy_config

    def list(self, video_id: str) -> "_FakeApi":
        if self.raises is not None:
            raise self.raises
        if self.disabled:
            raise TranscriptsDisabled(video_id)
        return self

    def find_manually_created_transcript(self, langs: _Langs) -> _Found:
        if not self.manual:
            raise _no_found()
        return _Found(False)

    def find_generated_transcript(self, langs: _Langs) -> _Found:
        if not self.auto:
            raise _no_found()
        return _Found(True)


def _patch(monkeypatch: pytest.MonkeyPatch, **flags: object) -> type[_FakeApi]:
    api = type("Api", (_FakeApi,), flags)
    monkeypatch.setattr(transcripts, "YouTubeTranscriptApi", api)
    return api


@pytest.mark.anyio
async def test_manual_preferred(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _patch(monkeypatch, manual=True, auto=True)
    t = await fetch_transcript(VID, ["en"], asyncio.Semaphore(1))
    assert t.source == "manual"
    assert t.language == "en"
    assert [ln.text for ln in t.lines] == ["hello", "world."]
    assert isinstance(api.last_http_client, requests.Session)
    adapter = api.last_http_client.adapters["https://"]
    assert isinstance(adapter, transcripts._TimeoutHTTPAdapter)
    assert adapter._pool_connections == 16 and adapter._pool_maxsize == 16


@pytest.mark.anyio
async def test_auto_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, auto=True)
    assert (await fetch_transcript(VID, ["en"], asyncio.Semaphore(1))).source == "auto"


@pytest.mark.anyio
async def test_none_when_no_transcript(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch)
    t = await fetch_transcript(VID, ["en"], asyncio.Semaphore(1))
    assert (t.source, t.lines, t.language) == ("none", [], None)


@pytest.mark.anyio
async def test_none_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, disabled=True)
    assert (await fetch_transcript(VID, ["en"], asyncio.Semaphore(1))).source == "none"


def _raising_api(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
    class Api:
        def __init__(self, http_client: object = None) -> None:
            self.http_client = http_client

        def list(self, video_id: str) -> None:
            raise exc

    monkeypatch.setattr(transcripts, "YouTubeTranscriptApi", Api)


@pytest.mark.parametrize(
    "exc", [requests.ConnectionError("down"), RuntimeError("parser broke"), KeyError("x")]
)
@pytest.mark.anyio
async def test_none_on_request_or_unexpected_error(
    monkeypatch: pytest.MonkeyPatch, exc: Exception
) -> None:
    _raising_api(monkeypatch, exc)
    assert (await fetch_transcript(VID, ["en"], asyncio.Semaphore(1))).source == "none"


@pytest.mark.anyio
async def test_none_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    class SlowApi(_FakeApi):
        def list(self, video_id: str) -> "_FakeApi":
            time.sleep(0.3)
            return self

    monkeypatch.setattr(transcripts, "YouTubeTranscriptApi", SlowApi)
    monkeypatch.setattr(transcripts, "FETCH_TIMEOUT_S", 0.05)
    t = await fetch_transcript(VID, ["en"], asyncio.Semaphore(1))
    assert t.source == "none"


@pytest.mark.parametrize("bad_id", ["", "short", "../evil1234", "too_long_1234", "bad char!11"])
@pytest.mark.anyio
async def test_invalid_video_id_returns_none_without_fetching(
    monkeypatch: pytest.MonkeyPatch, bad_id: str
) -> None:
    called = False

    class BoomApi:
        def __init__(self, http_client: object = None) -> None:
            nonlocal called
            called = True

    monkeypatch.setattr(transcripts, "YouTubeTranscriptApi", BoomApi)
    t = await fetch_transcript(bad_id, ["en"], asyncio.Semaphore(1))
    assert (t.video_id, t.source, t.lines) == (bad_id, "none", [])
    assert not called


@pytest.mark.anyio
async def test_runs_in_dedicated_transcript_executor(monkeypatch: pytest.MonkeyPatch) -> None:
    import threading

    seen_threads: list[str] = []

    class ThreadCheckApi(_FakeApi):
        def list(self, video_id: str) -> "_FakeApi":
            seen_threads.append(threading.current_thread().name)
            return super().list(video_id)

    ThreadCheckApi.auto = True
    monkeypatch.setattr(transcripts, "YouTubeTranscriptApi", ThreadCheckApi)
    t = await fetch_transcript(VID, ["en"], asyncio.Semaphore(1))
    assert t.source == "auto"
    assert seen_threads and seen_threads[0].startswith("transcript")
    assert transcripts._EXECUTOR._max_workers == transcripts.EXECUTOR_WORKERS


def test_timeout_adapter_applies_default_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_timeouts: list[object] = []

    def fake_super_send(
        self: HTTPAdapter,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: float | tuple[float | None, float | None] | None = None,
        verify: bool | str = True,
        cert: str | tuple[str, str] | None = None,
        proxies: dict[str, str] | None = None,
    ) -> requests.Response:
        seen_timeouts.append(timeout)
        return requests.Response()

    monkeypatch.setattr(HTTPAdapter, "send", fake_super_send)
    adapter = transcripts._TimeoutHTTPAdapter()
    req = requests.Request("GET", "https://example.com").prepare()
    adapter.send(req)
    adapter.send(req, timeout=1.5)
    assert seen_timeouts == [transcripts.REQUEST_TIMEOUT, 1.5]


@pytest.mark.anyio
@pytest.mark.parametrize("exc_cls", [RequestBlocked, IpBlocked])
async def test_blocked_flagged_and_counted(
    monkeypatch: pytest.MonkeyPatch, exc_cls: type[RequestBlocked]
) -> None:
    _patch(monkeypatch, raises=exc_cls(VID))
    before = transcripts.blocked_count()
    t = await fetch_transcript(VID, ["en"], asyncio.Semaphore(1))
    assert t.source == "none" and t.blocked is True
    assert transcripts.blocked_count() == before + 1


@pytest.mark.anyio
async def test_disabled_is_not_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, disabled=True)
    before = transcripts.blocked_count()
    t = await fetch_transcript(VID, ["en"], asyncio.Semaphore(1))
    assert t.source == "none" and t.blocked is False
    assert transcripts.blocked_count() == before


@pytest.mark.anyio
async def test_proxy_url_passed_to_library(monkeypatch: pytest.MonkeyPatch) -> None:
    from config import get_settings

    monkeypatch.setenv("TRANSCRIPT_PROXY_URL", "http://user:pw@proxy.example:8080")
    get_settings.cache_clear()
    api = _patch(monkeypatch, manual=True)
    await fetch_transcript(VID, ["en"], asyncio.Semaphore(1))
    cfg = api.last_proxy_config
    assert cfg is not None
    assert cfg.to_requests_dict()["https"] == "http://user:pw@proxy.example:8080"  # type: ignore[attr-defined]
    monkeypatch.setenv("TRANSCRIPT_PROXY_URL", "")
    get_settings.cache_clear()
    await fetch_transcript(VID, ["en"], asyncio.Semaphore(1))
    assert api.last_proxy_config is None
