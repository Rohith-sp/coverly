"""Transcript access and chapter parsing (PRD §6 F6, §10.2).

The only module that imports `youtube-transcript-api` (1.x instance API), so the source can be
swapped. Fallback: manual captions -> auto captions -> `source="none"`. Each fetch is bounded by
`FETCH_TIMEOUT_S`; a timed-out worker thread is abandoned (the library has no timeout option).
"""

import asyncio
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from requests.adapters import HTTPAdapter
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    CouldNotRetrieveTranscript,
    NoTranscriptFound,
    RequestBlocked,
)
from youtube_transcript_api.proxies import GenericProxyConfig

import transcript_queue
from config import get_settings
from schemas import Language, Transcript, TranscriptLine

log = logging.getLogger(__name__)

CONCURRENCY = 16
FETCH_TIMEOUT_S = 30.0
CONNECT_TIMEOUT_S = 5.0
READ_TIMEOUT_S = 20.0
REQUEST_TIMEOUT: tuple[float, float] = (CONNECT_TIMEOUT_S, READ_TIMEOUT_S)
POOL_SIZE = 16
EXECUTOR_WORKERS = 24  # > CONCURRENCY: timed-out threads are abandoned, not killed

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_CHAPTER = re.compile(
    r"^\s*(?:[-*•]\s*)?\(?((?:\d{1,2}:)?\d{1,2}:\d{2})\)?\s*[-\u2013\u2014:|]?\s*(\S.*?)\s*$"
)
_thread_local = threading.local()
_blocked_lock = threading.Lock()
_blocked_count = 0
_remote_ok = 0
_remote_timeouts = 0
_local_blocked_until = 0.0  # monotonic; auto mode skips local fetches until then
_EXECUTOR = ThreadPoolExecutor(max_workers=EXECUTOR_WORKERS, thread_name_prefix="transcript")


class _TimeoutHTTPAdapter(HTTPAdapter):
    """HTTPAdapter that enforces a default (connect, read) timeout when none is given."""

    def __init__(
        self,
        timeout: tuple[float, float] = REQUEST_TIMEOUT,
        pool_connections: int = POOL_SIZE,
        pool_maxsize: int = POOL_SIZE,
    ) -> None:
        self._timeout = timeout
        super().__init__(pool_connections=pool_connections, pool_maxsize=pool_maxsize)

    def send(
        self,
        request: requests.PreparedRequest,
        stream: bool = False,
        timeout: float | tuple[float | None, float | None] | None = None,
        verify: bool | str = True,
        cert: str | tuple[str, str] | None = None,
        proxies: dict[str, str] | None = None,
    ) -> requests.Response:
        effective = self._timeout if timeout is None else timeout
        return super().send(
            request, stream=stream, timeout=effective, verify=verify, cert=cert, proxies=proxies
        )


def _get_session() -> requests.Session:
    """Return a thread-local Session with bounded connection pool and default timeouts."""
    session = getattr(_thread_local, "session", None)
    if not isinstance(session, requests.Session):
        session = requests.Session()
        adapter = _TimeoutHTTPAdapter()
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        _thread_local.session = session
    return session


def languages_for(language: Language) -> list[str]:
    return ["en", "hi"] if language == "both" else [language]


def _empty(video_id: str, blocked: bool = False) -> Transcript:
    return Transcript(video_id=video_id, language=None, source="none", lines=[], blocked=blocked)


def blocked_count() -> int:
    """Process-wide count of fetches refused by YouTube (RequestBlocked / IpBlocked)."""
    with _blocked_lock:
        return _blocked_count


def _proxy_config() -> GenericProxyConfig | None:
    url = get_settings().transcript_proxy_url.strip()
    return GenericProxyConfig(http_url=url, https_url=url) if url else None


def _fetch_sync(video_id: str, languages: list[str]) -> Transcript:
    if not _VIDEO_ID.match(video_id):
        return _empty(video_id)
    try:
        listing = YouTubeTranscriptApi(
            proxy_config=_proxy_config(), http_client=_get_session()
        ).list(video_id)
        try:
            found = listing.find_manually_created_transcript(languages)
        except NoTranscriptFound:
            found = listing.find_generated_transcript(languages)
        fetched = found.fetch()
    except RequestBlocked as exc:  # includes IpBlocked: server IP refused, not "no transcript"
        global _blocked_count
        with _blocked_lock:
            _blocked_count += 1
        log.warning("stage=transcript video_id=%s blocked: %s", video_id, type(exc).__name__)
        return _empty(video_id, blocked=True)
    except CouldNotRetrieveTranscript as exc:
        # Covers NoTranscriptFound, TranscriptsDisabled, VideoUnavailable, ...
        log.info("stage=transcript video_id=%s none: %s", video_id, type(exc).__name__)
        return _empty(video_id)
    except requests.RequestException as exc:
        log.warning("stage=transcript video_id=%s request error: %s", video_id, type(exc).__name__)
        return _empty(video_id)
    except Exception as exc:  # noqa: BLE001  # last resort: one video never fails the job
        log.error("stage=transcript video_id=%s unexpected: %s", video_id, type(exc).__name__)
        return _empty(video_id)
    lines = [
        TranscriptLine(start_s=s.start, duration_s=s.duration, text=s.text.strip())
        for s in fetched.snippets
        if s.text.strip()
    ]
    source = "auto" if fetched.is_generated else "manual"
    return Transcript(video_id=video_id, language=fetched.language_code, source=source, lines=lines)


def remote_stats() -> tuple[int, int]:
    """Process-wide `(fetched by remote worker, timed out waiting for it)`."""
    with _blocked_lock:
        return _remote_ok, _remote_timeouts


async def _fetch_local(video_id: str, languages: list[str], sem: asyncio.Semaphore) -> Transcript:
    async with sem:
        loop = asyncio.get_running_loop()
        try:
            return await asyncio.wait_for(
                loop.run_in_executor(_EXECUTOR, _fetch_sync, video_id, languages),
                FETCH_TIMEOUT_S,
            )
        except TimeoutError:
            log.warning("stage=transcript video_id=%s timeout s=%.0f", video_id, FETCH_TIMEOUT_S)
            return _empty(video_id)


async def _fetch_remote(video_id: str, languages: list[str]) -> Transcript:
    """Enqueue for the home worker and poll the shared cache; times out as blocked."""
    global _remote_ok, _remote_timeouts
    cfg = get_settings()
    await asyncio.to_thread(transcript_queue.enqueue, video_id, languages)
    deadline = time.monotonic() + cfg.transcript_remote_wait_s
    delay = 1.0
    while True:
        status, source = await asyncio.to_thread(transcript_queue.poll, video_id)
        if source not in (None, "none"):
            tr = await asyncio.to_thread(transcript_queue.load, video_id)
            if tr is not None:
                with _blocked_lock:
                    _remote_ok += 1
                return tr
        if status == "done":  # worker finished: video has no transcript
            return _empty(video_id)
        if time.monotonic() >= deadline:
            break
        await asyncio.sleep(min(delay, max(0.0, deadline - time.monotonic())))
        delay = min(delay * 1.5, 10.0)
    with _blocked_lock:
        _remote_timeouts += 1
    log.warning("stage=transcript video_id=%s remote wait timed out", video_id)
    return _empty(video_id, blocked=True)


async def fetch_transcript(
    video_id: str, languages: list[str], sem: asyncio.Semaphore
) -> Transcript:
    """Never raises for missing/blocked/slow transcripts; returns `source="none"` instead.

    `blocked=True` marks YouTube refusing the server IP (or the remote worker not answering in
    time) so callers can report it. Mode comes from `TRANSCRIPT_MODE` (local/remote/auto).
    """
    global _local_blocked_until
    if not _VIDEO_ID.match(video_id):
        return _empty(video_id)
    mode = get_settings().transcript_mode
    if mode == "local":
        return await _fetch_local(video_id, languages, sem)
    if mode == "auto" and time.monotonic() >= _local_blocked_until:
        tr = await _fetch_local(video_id, languages, sem)
        if not tr.blocked:
            return tr
        _local_blocked_until = time.monotonic() + get_settings().transcript_block_cooldown_s
        log.warning("stage=transcript local blocked; using remote worker for next cooldown")
    return await _fetch_remote(video_id, languages)


def _to_seconds(stamp: str) -> int:
    seconds = 0
    for part in stamp.split(":"):
        seconds = seconds * 60 + int(part)
    return seconds


def parse_chapters(description: str, duration_s: int) -> list[tuple[int, int, str]]:
    """Chapters as (start_s, end_s, title).

    Extracts the first valid monotonically increasing block starting at 0:00 (>=2 entries),
    ignoring trailing or preceding non-chapter timestamps (e.g. promo links).
    """
    raw: list[tuple[int, str]] = []
    for line in description.splitlines():
        m = _CHAPTER.match(line)
        if m:
            raw.append((_to_seconds(m.group(1)), m.group(2)))
    starts: list[tuple[int, str]] = []
    for i, (sec, title) in enumerate(raw):
        if sec != 0 or sec >= duration_s:
            continue
        block: list[tuple[int, str]] = [(sec, title)]
        for nxt_sec, nxt_title in raw[i + 1 :]:
            if nxt_sec <= block[-1][0] or nxt_sec >= duration_s:
                break
            block.append((nxt_sec, nxt_title))
        if len(block) >= 2:
            starts = block
            break
    if not starts:
        return []
    ends = [s for s, _ in starts[1:]] + [duration_s]
    return [(s, e, t) for (s, t), e in zip(starts, ends, strict=True)]
