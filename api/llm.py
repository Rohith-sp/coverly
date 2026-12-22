"""Provider-agnostic chat client (OpenAI-compatible endpoints) with JSON mode, key rotation, rate
limiting, retries and a provider fallback chain. PRD §10.3, docs/PRODUCTION_PLAN.md §2.1.
No SDK: one shared `httpx.AsyncClient` is passed in.
"""

import asyncio
import json
import logging
import random
import re
import time
from typing import Literal

import httpx
from pydantic import BaseModel, ValidationError

from config import LLMProvider, Settings, get_settings

log = logging.getLogger(__name__)

PROVIDER_COOLDOWN_S = 60.0  # skip a provider this long after it fails over to the next one
FALLTHROUGH_STATUSES = frozenset({401, 403, 404, 429})  # plus 5xx and transport errors (None)
APP_NAME = "Coverly"
TIMEOUT = httpx.Timeout(20.0, connect=5.0)
TEMPERATURE = 0.1
MAX_TRIES = 3  # per HTTP request, retries only on 5xx / transport errors
MAX_429_TRIES = 6  # bounded retries for 429 rate-limit waits/rotations
BACKOFF_BASE_S = 1.0  # 1 s, 2 s, ... plus up to 1 s jitter
MAX_RETRY_AFTER_S = 60.0
MIN_REMAINING_TOKENS = 3500  # proactively rotate/wait before a tagging batch hits TPM 429

# Per-key request bucket: rate comes from NAME_RPM (default 30 for groq, 10 otherwise).
RATE_LIMIT_BURST = 5

Tier = Literal["large", "small"]


class LLMError(Exception):
    """Base class for LLM failures."""


class LLMConfigError(LLMError):
    """No API key or no model configured."""


class LLMRequestError(LLMError):
    """HTTP request failed (non-retryable status, or retries exhausted).

    `tokens` counts tokens already spent by earlier calls of the same `complete_json`.
    """

    def __init__(self, message: str, status: int | None = None, tokens: int = 0) -> None:
        super().__init__(message)
        self.status = status
        self.tokens = tokens


class _JSONValidateFailed(LLMRequestError):
    """Groq rejected the model's own output as invalid JSON (400 json_validate_failed)."""


class _ResponseFormatRejected(LLMRequestError):
    """Provider returned 400 because it does not support `response_format`."""


class LLMValidationError(LLMError):
    """Model output was not valid JSON for the schema, twice."""

    def __init__(self, message: str, tokens: int) -> None:
        super().__init__(message)
        self.tokens = tokens


async def _sleep(seconds: float) -> None:
    """Indirection so tests can skip real waiting."""
    await asyncio.sleep(seconds)


class TokenBucket:
    """Async token bucket. Reservation happens without awaiting, so it is race-free on one loop."""

    def __init__(self, rate_per_min: float, burst: int) -> None:
        self.rate = rate_per_min / 60.0
        self.capacity = float(burst)
        self.tokens = float(burst)
        self.updated = time.monotonic()

    async def acquire(self) -> None:
        now = time.monotonic()
        self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
        self.updated = now
        self.tokens -= 1.0  # may go negative: later callers queue behind earlier reservations
        if self.tokens < 0:
            await _sleep(-self.tokens / self.rate)


_bucket: TokenBucket | None = None  # optional single-bucket override for tests
_Key = tuple[str, int]  # (provider name, key index)
_buckets: dict[tuple[str, int, Tier], TokenBucket] = {}
_key_sems: dict[tuple[str, int, Tier], asyncio.Semaphore] = {}
_key_index: dict[str, int] = {}
_blocked_until: dict[_Key, float] = {}
_dead_keys: set[_Key] = set()  # keys rejected with 401/403, dropped for the process lifetime
_provider_blocked: dict[str, float] = {}
_no_json_mode: set[str] = set()  # providers that rejected `response_format`; process lifetime
_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)")


def reset_limiters() -> None:
    """Reset per-key buckets, semaphores, rotation, cooldown and dropped-key state."""
    global _bucket
    _buckets.clear()
    _key_sems.clear()
    _blocked_until.clear()
    _dead_keys.clear()
    _provider_blocked.clear()
    _no_json_mode.clear()
    _key_index.clear()
    _bucket = None


def _key_sem(name: str, key_index: int, tier: Tier) -> asyncio.Semaphore:
    key = (name, key_index, tier)
    sem = _key_sems.get(key)
    if sem is None:
        # Serialize small-tier batches per key (1 in-flight per key) to prevent TPM stampedes.
        sem = asyncio.Semaphore(1 if tier == "small" else 4)
        _key_sems[key] = sem
    return sem


def _bucket_for(prov: LLMProvider, key_index: int, tier: Tier) -> TokenBucket:
    if _bucket is not None:
        return _bucket
    key = (prov.name, key_index, tier)
    bucket = _buckets.get(key)
    if bucket is None:
        bucket = TokenBucket(prov.rpm, RATE_LIMIT_BURST)
        _buckets[key] = bucket
    return bucket


def _live_keys(name: str, n_keys: int) -> list[int]:
    return [i for i in range(n_keys) if (name, i) not in _dead_keys]


async def _acquire_key(name: str, n_keys: int) -> int | None:
    """Return an unblocked live key index via round-robin, waiting only if all are cooled down.

    Returns None when every key of the provider was dropped (401/403).
    """
    while True:
        live = _live_keys(name, n_keys)
        if not live:
            return None
        now = time.monotonic()
        start = _key_index.get(name, 0)
        order = sorted(live, key=lambda i: (i - start) % n_keys)
        for idx in order:
            if _blocked_until.get((name, idx), 0.0) <= now:
                _key_index[name] = (idx + 1) % n_keys
                return idx
        earliest_idx = min(order, key=lambda i: _blocked_until[(name, i)])
        target = _blocked_until[(name, earliest_idx)]
        await _sleep(max(0.0, target - now))
        if (name, earliest_idx) in _dead_keys:
            continue
        if _blocked_until.get((name, earliest_idx), 0.0) <= target:
            _blocked_until.pop((name, earliest_idx), None)
        _key_index[name] = (earliest_idx + 1) % n_keys
        return earliest_idx


def _model_for(prov: LLMProvider, tier: Tier) -> str:
    return prov.model_large if tier == "large" else prov.model_small


def _usable(settings: Settings, tier: Tier) -> list[LLMProvider]:
    """Configured providers for `tier`, in order, that have a base URL, a key and a model."""
    return [
        p for p in settings.llm_providers_for(tier) if p.base_url and p.keys and _model_for(p, tier)
    ]


def _retry_after(resp: httpx.Response) -> float | None:
    value = resp.headers.get("retry-after")
    if value is None:
        return None
    try:
        return min(max(float(value), 0.0), MAX_RETRY_AFTER_S)
    except ValueError:
        return None


def _backoff(attempt: int) -> float:
    return BACKOFF_BASE_S * 2.0 ** (attempt - 1) + random.uniform(0, 1)  # noqa: S311  # jitter


def _parse_duration_s(raw: str | None) -> float | None:
    if not raw:
        return None
    parts = _DURATION_PART.findall(raw.strip().lower())
    if not parts:
        try:
            return min(max(float(raw), 0.0), MAX_RETRY_AFTER_S)
        except ValueError:
            return None
    scale = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0}
    total = sum(float(num) * scale[unit] for num, unit in parts)
    return min(max(total, 0.0), MAX_RETRY_AFTER_S)


def _update_quota_cooldown(resp: httpx.Response, key: _Key, tier: Tier) -> None:
    """Proactively cool down a key when rate-limit headers report remaining tokens below a batch."""
    if tier != "small":
        return
    rem_raw = resp.headers.get("x-ratelimit-remaining-tokens")
    if rem_raw is None:
        return
    try:
        remaining = int(float(rem_raw))
    except ValueError:
        return
    if remaining >= MIN_REMAINING_TOKENS:
        return
    reset_s = _parse_duration_s(resp.headers.get("x-ratelimit-reset-tokens"))
    if reset_s is not None and reset_s > 0:
        now = time.monotonic()
        _blocked_until[key] = max(_blocked_until.get(key, 0.0), now + reset_s)


def _headers(prov: LLMProvider, key: str, settings: Settings) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {key}"}
    if prov.name == "openrouter" or "openrouter.ai" in prov.base_url:
        headers["HTTP-Referer"] = settings.cors_origin
        headers["X-Title"] = APP_NAME
    return headers


async def _post(
    client: httpx.AsyncClient,
    prov: LLMProvider,
    body: dict[str, object],
    tier: Tier,
    settings: Settings,
    can_fall: bool = False,
) -> dict[str, object]:
    """POST to one provider with rate limiting, key rotation on 429 and bounded retries.

    Returns the JSON body. With `can_fall`, a 429 that leaves no usable key raises at once so the
    caller can try the next provider instead of sleeping. 401/403 drops the key for good.
    """
    name = prov.name
    n_keys = len(prov.keys)
    url = f"{prov.base_url}/chat/completions"
    err_tries = 0
    rate_tries = 0
    auth_status = 401
    while True:
        key_idx = await _acquire_key(name, n_keys)
        if key_idx is None:
            raise LLMRequestError(f"{name}: all API keys were rejected", auth_status)
        slot = (name, key_idx)
        async with _key_sem(name, key_idx, tier):
            await _bucket_for(prov, key_idx, tier).acquire()
            start = time.monotonic()
            try:
                resp = await client.post(
                    url,
                    json=body,
                    headers=_headers(prov, prov.keys[key_idx], settings),
                    timeout=TIMEOUT,
                )
            except httpx.TransportError as exc:
                err_tries += 1
                reason = f"{type(exc).__name__}"
                status: int | None = None
            else:
                status = resp.status_code
                if status < 400:
                    _update_quota_cooldown(resp, slot, tier)
                    try:
                        data = resp.json()
                    except json.JSONDecodeError as exc:
                        raise LLMRequestError(f"{name} returned a non-JSON body", status) from exc
                    if not isinstance(data, dict):
                        raise LLMRequestError(f"{name} returned a non-object body", status)
                    ms = int((time.monotonic() - start) * 1000)
                    tokens = _content_and_tokens(data)[1]
                    log.info(
                        "llm call provider=%s tier=%s tokens=%s ms=%d attempt=%d",
                        name,
                        tier,
                        tokens,
                        ms,
                        err_tries + rate_tries + 1,
                    )
                    return data
                reason = f"HTTP {status}"
                if status in (401, 403):
                    _dead_keys.add(slot)
                    auth_status = status
                    log.error("llm key dropped provider=%s key=%d reason=%s", name, key_idx, reason)
                    continue
                if status == 429:
                    rate_tries += 1
                    wait = _retry_after(resp) or _parse_duration_s(
                        resp.headers.get("x-ratelimit-reset-tokens")
                    )
                    now = time.monotonic()
                    cooldown = wait if wait is not None else _backoff(rate_tries)
                    _blocked_until[slot] = max(_blocked_until.get(slot, 0.0), now + cooldown)
                    if rate_tries >= MAX_429_TRIES:
                        raise LLMRequestError(
                            f"{name} failed after {MAX_429_TRIES} rate-limit tries: {reason}",
                            status,
                        )
                    live = _live_keys(name, n_keys)
                    if any(_blocked_until.get((name, i), 0.0) <= now for i in live):
                        log.warning(
                            "llm retry provider=%s tier=%s reason=%s attempt=%d wait_s=0.0",
                            name,
                            tier,
                            reason,
                            rate_tries,
                        )
                        continue
                    if can_fall:
                        raise LLMRequestError(f"{name}: every key is rate limited", status)
                    earliest_idx = min(live, key=lambda i: _blocked_until[(name, i)])
                    target = _blocked_until[(name, earliest_idx)]
                    delay = max(0.0, target - now)
                    log.warning(
                        "llm retry provider=%s tier=%s reason=%s attempt=%d wait_s=%.1f",
                        name,
                        tier,
                        reason,
                        rate_tries,
                        delay,
                    )
                    await _sleep(delay)
                    if _blocked_until.get((name, earliest_idx), 0.0) <= target:
                        _blocked_until.pop((name, earliest_idx), None)
                    _key_index[name] = earliest_idx
                    continue
                if status < 500:
                    if status == 400 and _error_code(resp) == "json_validate_failed":
                        raise _JSONValidateFailed(f"{name} json_validate_failed", status)
                    if status == 400 and "response_format" in body and _mentions_json(resp):
                        raise _ResponseFormatRejected(f"{name} rejected response_format", status)
                    raise LLMRequestError(f"{name} returned HTTP {status}", status)
                err_tries += 1
        if err_tries >= MAX_TRIES:
            raise LLMRequestError(f"{name} failed after {MAX_TRIES} tries: {reason}", status)
        delay = _backoff(err_tries)
        log.warning(
            "llm retry provider=%s tier=%s reason=%s attempt=%d wait_s=%.1f",
            name,
            tier,
            reason,
            err_tries,
            delay,
        )
        await _sleep(delay)


def _mentions_json(resp: httpx.Response) -> bool:
    text = resp.text.lower()
    return "response_format" in text or "json" in text


def _error_code(resp: httpx.Response) -> str | None:
    try:
        data = resp.json()
    except json.JSONDecodeError:
        return None
    error = data.get("error") if isinstance(data, dict) else None
    code = error.get("code") if isinstance(error, dict) else None
    return code if isinstance(code, str) else None


def _content_and_tokens(data: dict[str, object]) -> tuple[str, int]:
    usage = data.get("usage")
    tokens = usage.get("total_tokens", 0) if isinstance(usage, dict) else 0
    content = ""
    choices = data.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        message = choices[0].get("message")
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            content = message["content"]
    return content, int(tokens) if isinstance(tokens, int) else 0


def _falls_through(status: int | None) -> bool:
    return status is None or status in FALLTHROUGH_STATUSES or status >= 500


async def _post_chain(
    client: httpx.AsyncClient,
    chain: list[LLMProvider],
    system: str,
    user: str,
    tier: Tier,
    settings: Settings,
) -> dict[str, object]:
    """Try providers in order; a failing one is cooled down and the next one takes over."""
    now = time.monotonic()
    ready = [p for p in chain if _provider_blocked.get(p.name, 0.0) <= now]
    order = ready or chain  # all cooled down: try them anyway rather than fail outright
    for i, prov in enumerate(order):
        body: dict[str, object] = {
            "model": _model_for(prov, tier),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object"},
            "temperature": TEMPERATURE,
        }
        if prov.name in _no_json_mode:
            del body["response_format"]
        last = i == len(order) - 1
        try:
            try:
                return await _post(client, prov, body, tier, settings, can_fall=not last)
            except _ResponseFormatRejected:
                _no_json_mode.add(prov.name)
                log.warning("llm provider=%s rejected response_format; retrying without", prov.name)
                del body["response_format"]
                return await _post(client, prov, body, tier, settings, can_fall=not last)
        except _JSONValidateFailed:
            raise
        except LLMRequestError as exc:
            if last or not _falls_through(exc.status):
                raise
            _provider_blocked[prov.name] = time.monotonic() + PROVIDER_COOLDOWN_S
            log.warning(
                "llm fallback from provider=%s tier=%s status=%s: %s",
                prov.name,
                tier,
                exc.status,
                exc,
            )
    raise LLMConfigError("no LLM provider available")  # unreachable: `order` is never empty


async def complete_json[T: BaseModel](
    client: httpx.AsyncClient,
    model: Tier,
    system: str,
    user: str,
    schema: type[T],
    settings: Settings | None = None,
) -> tuple[T, int]:
    """Chat completion in JSON mode, validated against `schema`.

    Returns (object, total tokens). Invalid output (including Groq's 400 json_validate_failed)
    is retried once (tokens of both calls count), then `LLMValidationError` is raised.
    `LLMRequestError.tokens` carries tokens spent before a request failure.
    Providers come from env (`LLM_PROVIDERS[_SMALL|_LARGE]`); see `Settings.llm_providers_for`.
    """
    settings = settings or get_settings()
    chain = _usable(settings, model)
    if not chain:
        raise LLMConfigError(
            f"no LLM provider has a key and LLM_MODEL_{model.upper()} / NAME_MODEL_{model.upper()}"
        )
    total = 0
    error = ""
    for _ in range(2):
        try:
            data = await _post_chain(client, chain, system, user, model, settings)
        except _JSONValidateFailed:
            error = "json_validate_failed"
            log.warning("llm invalid output tier=%s schema=%s: %s", model, schema.__name__, error)
            continue
        except LLMRequestError as exc:
            exc.tokens += total
            raise
        content, tokens = _content_and_tokens(data)
        total += tokens
        try:
            return schema.model_validate(json.loads(content)), total
        except (json.JSONDecodeError, ValidationError) as exc:
            error = type(exc).__name__
            log.warning("llm invalid output tier=%s schema=%s: %s", model, schema.__name__, error)
    raise LLMValidationError(f"invalid {schema.__name__} output twice: {error}", total)
