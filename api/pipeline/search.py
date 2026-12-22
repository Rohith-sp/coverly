"""YouTube Data API v3 search + metadata (PRD §6 F5-F6, §10.1). No DB, no caching here.

The caller passes an `httpx.AsyncClient` and persists/caches what is returned.
The API key goes in the `X-Goog-Api-Key` header (never the URL, which httpx logs).
`search_topic` makes exactly one `search.list` attempt (no retry, docs/CLAUDE.md §5.6);
`videos.list` batches retry on 429/5xx/transport errors. `search_topic` / `_fetch_videos_batch`
raise `QuotaExceededError` or `httpx.HTTPError`; the batch helpers `search_topics` /
`fetch_videos` catch both per topic/batch and return partial results (with `quota_exceeded=True`
on quota), so the job runner can finish with reduced coverage (docs/CLAUDE.md §5.5).
"""

import asyncio
import logging
import random
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, NamedTuple, TypeGuard

import httpx

from schemas import Language, Topic, Video

log = logging.getLogger(__name__)

API_BASE = "https://www.googleapis.com/youtube/v3"
SEARCH_COST = 100
VIDEOS_COST = 1
VIDEOS_BATCH = 50
CONCURRENCY = 16  # concurrency only; quota is still one search.list per topic
MAX_TRIES = 3
BACKOFF_BASE_S = 1.0  # tests set this to 0
TIMEOUT = httpx.Timeout(20.0, connect=5.0)
MIN_DURATION_S = 120  # Shorts and clips are too short to teach a topic
FALLBACK_KEEP = 3  # videos kept for a topic whose whole pool fails the filters

_VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")

# JSON from the API is untyped.
JSON = dict[str, Any]


class QuotaExceededError(Exception):
    """YouTube returned 403 quotaExceeded (or rateLimitExceeded); stop calling the API."""


@dataclass
class _Meter:
    """Quota units spent by requests actually sent."""

    units: int = 0


class SearchOutcome(NamedTuple):
    video_ids: dict[str, list[str]]  # topic_id -> ids in relevance order
    quota_units: int
    quota_exceeded: bool


class VideosOutcome(NamedTuple):
    videos: list[Video]
    quota_units: int
    quota_exceeded: bool


# Leading numbering ("1.2", "Module 3:", "Unit 2 -") carries no search signal.
_NUMBERING = re.compile(
    r"^\s*(?:(?:module|unit|chapter|week|part|section|lesson)\s*)?[0-9ivx]+(?:\.[0-9]+)*"
    r"\s*[:.)\-]*\s+",
    re.IGNORECASE,
)
# Leading filler that narrows YouTube matching without adding meaning.
_FILLER = re.compile(
    r"^(?:an?\s+)?(?:introduction|intro|overview|basics|fundamentals|understanding|"
    r"what\s+is|what\s+are|the)\s+(?:(?:to|of)(?:\s+|$))?(?:(?:an?|the)\s+)?",
    re.IGNORECASE,
)
_WORD = re.compile(r"[\w+#]+", re.UNICODE)
MODULE_CONTEXT_MAX_WORDS = 3  # a longer module name makes the query narrow and noisy


def _clean(text: str) -> str:
    cleaned = _NUMBERING.sub("", text.strip())
    stripped = _FILLER.sub("", cleaned)
    return " ".join((stripped or cleaned).split())


def _in_name(word: str, name_words: list[str]) -> bool:
    """True if `word` (or a shared stem like sort/sorting) already appears in the name."""
    return any(
        w == word or (min(len(w), len(word)) >= 3 and (w.startswith(word) or word.startswith(w)))
        for w in name_words
    )


_KEY_PUNCT = re.compile(r"[^\w\s+#]+")  # keep + and # so "c++" / "c#" stay distinct from "c"
_FILLER_PHRASES = re.compile(
    r"\b(?:an? )?(?:introduction to|intro to|introduction|what is|what are|what s|how to"
    r"|tutorials?|explained|for beginners|for dummies|crash course|full course|deep dive)\b"
)
_TRAILING_WORDS = frozenset(
    {"beginner", "beginners", "basic", "basics", "advanced", "intermediate", "interview",
     "algorithm", "algorithms", "course", "guide", "hindi"}
)  # fmt: skip


def normalize_query(query: str) -> str:
    """Cache key form of a search query so near-identical topics share one entry.

    Casefold, drop punctuation and filler ("introduction to", "what is", "tutorial",
    "explained"), collapse whitespace, strip trailing level words. Never returns an empty
    string for a non-empty query.
    """
    text = _KEY_PUNCT.sub(" ", unicodedata.normalize("NFKC", query).casefold())
    text = " ".join(text.split())
    words = " ".join(_FILLER_PHRASES.sub(" ", text).split()).split()
    while words and words[-1] in _TRAILING_WORDS:
        words.pop()
    return " ".join(words) or text


def cache_key(topic: Topic, language: Language) -> str:
    """`search_cache.query` value for a topic (language is the other half of the key)."""
    return normalize_query(build_query(topic, language))


def build_query(topic: Topic, language: Language) -> str:
    """Topic name, plus the module only when it is short and adds new words; deterministic."""
    name = _clean(topic.name) or topic.name.strip()
    module = _clean(topic.module)
    name_words = [w.lower() for w in _WORD.findall(name)]
    module_words = [w.lower() for w in _WORD.findall(module)]
    parts = [name]
    if (
        module_words
        and len(module_words) <= MODULE_CONTEXT_MAX_WORDS
        and not all(_in_name(w, name_words) for w in module_words)
    ):
        parts.append(module)
    query = " ".join([*parts, "tutorial"])
    return f"{query} hindi" if language == "hi" else query


def parse_duration(iso: str) -> int:
    """ISO-8601 duration (PT1H2M3S, P1DT2H, PT45S) to seconds; unparseable -> 0."""
    m = _DURATION.match(iso)
    if not m:
        return 0
    d, h, mi, s = (int(g) if g else 0 for g in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def _is_quota_error(resp: httpx.Response) -> bool:
    if resp.status_code != 403:
        return False
    try:
        payload = resp.json()
    except ValueError:
        return False
    if not isinstance(payload, dict):
        return False
    error = payload.get("error")
    if not isinstance(error, dict):
        return False
    errors = error.get("errors")
    if not isinstance(errors, list):
        return False
    return any(
        isinstance(e, dict) and e.get("reason") in ("quotaExceeded", "rateLimitExceeded")
        for e in errors
    )


def _valid_id(video_id: object) -> TypeGuard[str]:
    return isinstance(video_id, str) and bool(_VIDEO_ID.match(video_id))


def _require_api_key(api_key: str) -> str:
    stripped = api_key.strip()
    if not stripped:
        raise ValueError("YOUTUBE_API_KEY is empty")
    return stripped


def _describe(exc: httpx.HTTPError) -> str:
    """Error type and status only: the exception text may contain the request URL."""
    if isinstance(exc, httpx.HTTPStatusError):
        return f"{type(exc).__name__} status={exc.response.status_code}"
    return type(exc).__name__


async def _get(
    client: httpx.AsyncClient,
    path: str,
    params: dict[str, str | int],
    api_key: str,
    *,
    tries: int,
    cost: int,
    meter: _Meter,
) -> JSON:
    """GET, retrying 429/5xx/transport errors up to `tries` (jittered backoff).

    Adds `cost` to `meter` for every attempt that reached the server.
    """
    url = f"{API_BASE}/{path}"
    headers = {"X-Goog-Api-Key": _require_api_key(api_key)}
    for attempt in range(1, tries + 1):
        try:
            resp = await client.get(url, params=params, headers=headers, timeout=TIMEOUT)
        except httpx.TransportError as exc:
            if not isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout):
                meter.units += cost  # may have been processed server-side
            if attempt == tries:
                raise
            log.warning("youtube %s transport error try=%d: %s", path, attempt, type(exc).__name__)
        else:
            if _is_quota_error(resp):
                raise QuotaExceededError(path)
            if resp.status_code in (400, 403):
                resp.raise_for_status()
            meter.units += cost
            if resp.status_code != 429 and resp.status_code < 500:
                resp.raise_for_status()
                try:
                    body = resp.json()
                except ValueError as exc:
                    raise httpx.DecodingError(
                        "YouTube returned invalid JSON", request=resp.request
                    ) from exc
                if not isinstance(body, dict):
                    raise httpx.DecodingError(
                        "YouTube returned non-object JSON", request=resp.request
                    )
                return body
            if attempt == tries:
                resp.raise_for_status()
            log.warning("youtube %s status=%d try=%d", path, resp.status_code, attempt)
        await asyncio.sleep(BACKOFF_BASE_S * 2 ** (attempt - 1) * (0.5 + random.random()))  # noqa: S311
    raise AssertionError("unreachable")  # pragma: no cover


async def search_topic(
    client: httpx.AsyncClient,
    api_key: str,
    topic: Topic,
    language: Language,
    max_results: int,
    meter: _Meter | None = None,
) -> list[str]:
    """Exactly one `search.list` attempt (100 units) for one topic; returns valid video ids.

    No caption filter, no retry. `relevanceLanguage` is omitted for "both".
    """
    key = _require_api_key(api_key)
    params: dict[str, str | int] = {
        "part": "snippet",
        "type": "video",
        "maxResults": max_results,
        "q": build_query(topic, language),
        # Free quality filters: same 100 units per call (YouTube Data API v3 search.list).
        "order": "relevance",
        "safeSearch": "moderate",
        "videoEmbeddable": "true",  # requires type=video
    }
    if language != "both":
        params["relevanceLanguage"] = language
    data = await _get(
        client, "search", params, key, tries=1, cost=SEARCH_COST, meter=meter or _Meter()
    )
    items = data.get("items")
    if not isinstance(items, list):
        return []
    ids: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id")
        if isinstance(raw_id, dict):
            vid = raw_id.get("videoId")
            if _valid_id(vid):
                ids.append(vid)
    return ids


async def search_topics(
    client: httpx.AsyncClient,
    api_key: str,
    topics: list[Topic],
    language: Language,
    max_results: int,
) -> SearchOutcome:
    """Search every topic (bounded concurrency). Stops spending quota once it is exhausted."""
    key = _require_api_key(api_key)
    sem = asyncio.Semaphore(CONCURRENCY)
    results: dict[str, list[str]] = {}
    meter = _Meter()
    exhausted = False

    async def one(topic: Topic) -> None:
        nonlocal exhausted
        async with sem:
            if exhausted:
                return
            try:
                ids = await search_topic(client, key, topic, language, max_results, meter)
            except QuotaExceededError:
                exhausted = True
                log.error("stage=search topic=%s quota exceeded", topic.topic_id)
                return
            except httpx.HTTPError as exc:
                log.error("stage=search topic=%s failed: %s", topic.topic_id, _describe(exc))
                return
            results[topic.topic_id] = ids

    await asyncio.gather(*(one(t) for t in topics))
    log.info("stage=search topics=%d done=%d units=%d", len(topics), len(results), meter.units)
    return SearchOutcome(results, meter.units, exhausted)


def _str_field(mapping: JSON, key: str) -> str:
    val = mapping.get(key)
    return val if isinstance(val, str) else ""


def _int_field(mapping: JSON, key: str) -> int:
    val = mapping.get(key)
    if isinstance(val, bool) or val is None:
        return 0
    if isinstance(val, int):
        return max(val, 0)
    if isinstance(val, str):
        try:
            return max(int(val), 0)
        except ValueError:
            return 0
    return 0


def _to_video(item: JSON) -> Video | None:
    vid = item.get("id")
    if not _valid_id(vid):
        return None
    raw_snippet = item.get("snippet")
    snippet: JSON = raw_snippet if isinstance(raw_snippet, dict) else {}
    raw_stats = item.get("statistics")
    stats: JSON = raw_stats if isinstance(raw_stats, dict) else {}
    raw_details = item.get("contentDetails")
    details: JSON = raw_details if isinstance(raw_details, dict) else {}
    published = snippet.get("publishedAt")
    return Video(
        id=vid,
        title=_str_field(snippet, "title"),
        channel_id=_str_field(snippet, "channelId"),
        channel_title=_str_field(snippet, "channelTitle"),
        duration_s=parse_duration(_str_field(details, "duration")),
        views=_int_field(stats, "viewCount"),
        likes=_int_field(stats, "likeCount"),
        published_at=published if isinstance(published, str) else None,
        description=_str_field(snippet, "description"),
    )


async def _fetch_videos_batch(
    client: httpx.AsyncClient, api_key: str, ids: list[str], meter: _Meter
) -> list[Video]:
    """One `videos.list` call (1 unit) for up to 50 ids. Unknown/deleted ids are omitted."""
    key = _require_api_key(api_key)
    params: dict[str, str | int] = {
        "part": "snippet,contentDetails,statistics",
        "id": ",".join(ids),
        "maxResults": VIDEOS_BATCH,
    }
    data = await _get(client, "videos", params, key, tries=MAX_TRIES, cost=VIDEOS_COST, meter=meter)
    items = data.get("items")
    if not isinstance(items, list):
        return []
    return [
        v
        for item in items
        if isinstance(item, dict) and not _is_broadcast(item) and (v := _to_video(item)) is not None
    ]


def _is_broadcast(item: JSON) -> bool:
    """Live or upcoming broadcasts have no stable content to cover."""
    snippet = item.get("snippet")
    if not isinstance(snippet, dict):
        return False
    return snippet.get("liveBroadcastContent") in ("live", "upcoming")


def filter_candidates(
    ids_by_topic: dict[str, list[str]],
    videos: dict[str, Video],
    min_views: int,
    min_duration_s: int = MIN_DURATION_S,
    fallback_keep: int = FALLBACK_KEEP,
) -> dict[str, list[str]]:
    """Drop Shorts/very short videos and low-view videos per topic, keeping search order.

    Ids without metadata are dropped (nothing can be built from them). If filtering would
    empty a topic, its `fallback_keep` best videos (long enough first, then most viewed) stay,
    so a weak topic still gets partial coverage instead of none. Pure, no I/O.
    """
    out: dict[str, list[str]] = {}
    for tid, ids in ids_by_topic.items():
        known = [v for v in dict.fromkeys(ids) if v in videos]
        kept = [
            v
            for v in known
            if videos[v].duration_s >= min_duration_s and videos[v].views >= min_views
        ]
        if not kept and known:
            best = sorted(
                known,
                key=lambda v: (videos[v].duration_s >= min_duration_s, videos[v].views),
                reverse=True,
            )[:fallback_keep]
            chosen = set(best)
            kept = [v for v in known if v in chosen]
        out[tid] = kept
    return out


async def fetch_videos(
    client: httpx.AsyncClient, api_key: str, video_ids: list[str]
) -> VideosOutcome:
    """Metadata for valid ids (deduped, order kept), batched by 50, bounded concurrency."""
    key = _require_api_key(api_key)
    unique = [v for v in dict.fromkeys(video_ids) if _valid_id(v)]
    chunks = [unique[i : i + VIDEOS_BATCH] for i in range(0, len(unique), VIDEOS_BATCH)]
    sem = asyncio.Semaphore(CONCURRENCY)
    out: dict[int, list[Video]] = {}
    meter = _Meter()
    exhausted = False

    async def one(idx: int, chunk: list[str]) -> None:
        nonlocal exhausted
        async with sem:
            if exhausted:
                return
            try:
                out[idx] = await _fetch_videos_batch(client, key, chunk, meter)
            except QuotaExceededError:
                exhausted = True
                log.error("stage=metadata batch=%d quota exceeded", idx)
            except httpx.HTTPError as exc:
                log.error("stage=metadata batch=%d failed: %s", idx, _describe(exc))

    await asyncio.gather(*(one(i, c) for i, c in enumerate(chunks)))
    videos = [v for i in sorted(out) for v in out[i]]
    log.info("stage=metadata ids=%d videos=%d units=%d", len(unique), len(videos), meter.units)
    return VideosOutcome(videos, meter.units, exhausted)
