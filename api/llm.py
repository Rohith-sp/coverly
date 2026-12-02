"""Groq chat client (OpenAI-compatible endpoint) with JSON mode, key rotation, rate limiting
and retries. PRD §10.3, docs/PLAN.md §3. No SDK: one shared `httpx.AsyncClient` is passed in.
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

from config import Settings, get_settings

log = logging.getLogger(__name__)

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
TIMEOUT = httpx.Timeout(20.0, connect=5.0)
TEMPERATURE = 0.1
MAX_TRIES = 3  # per HTTP request, retries only on 5xx / transport errors
MAX_429_TRIES = 6  # bounded retries for 429 rate-limit waits/rotations
BACKOFF_BASE_S = 1.0  # 1 s, 2 s, ... plus up to 1 s jitter
MAX_RETRY_AFTER_S = 60.0
MIN_REMAINING_TOKENS = 3500  # proactively rotate/wait before a tagging batch hits TPM 429

# Groq free-tier assumptions (per key, ~30 requests/min on most models). Verify in the Groq
# console; two keys roughly double it, but the bucket stays conservative and process-wide.
RATE_LIMIT_RPM = 30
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
_buckets: dict[tuple[int, Tier], TokenBucket] = {}
_key_sems: dict[tuple[int, Tier], asyncio.Semaphore] = {}
_key_index = 0
_blocked_until: dict[int, float] = {}
_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)")


def reset_limiters() -> None:
    """Reset per-(key, tier) token buckets, semaphores, and key-rotation cooldown state."""
    global _key_index, _bucket
    _buckets.clear()
    _key_sems.clear()
    _blocked_until.clear()
    _key_index = 0
    _bucket = None


def _key_sem(key_index: int, tier: Tier) -> asyncio.Semaphore:
    key = (key_index, tier)
    sem = _key_sems.get(key)
    if sem is None:
        # Serialize small-tier batches per key (1 in-flight per key) to prevent TPM stampedes.
        sem = asyncio.Semaphore(1 if tier == "small" else 4)
        _key_sems[key] = sem
    return sem


def _bucket_for(key_index: int, tier: Tier) -> TokenBucket:
    if _bucket is not None:
        return _bucket
    key = (key_index, tier)
    bucket = _buckets.get(key)
    if bucket is None:
        bucket = TokenBucket(RATE_LIMIT_RPM, RATE_LIMIT_BURST)
        _buckets[key] = bucket
    return bucket


async def _acquire_key(n_keys: int) -> int:
    """Return an unblocked key index via round-robin, waiting only if all keys are cooled down."""
    global _key_index
    while True:
        now = time.monotonic()
        for offset in range(n_keys):
            idx = (_key_index + offset) % n_keys
            if _blocked_until.get(idx, 0.0) <= now:
                _key_index = (idx + 1) % n_keys
                return idx
        earliest_idx = min(
            ((_key_index + offset) % n_keys for offset in range(n_keys)),
            key=lambda i: _blocked_until[i],
        )
        target = _blocked_until[earliest_idx]
        delay = max(0.0, target - now)
        await _sleep(delay)
        if _blocked_until.get(earliest_idx, 0.0) <= target:
            _blocked_until.pop(earliest_idx, None)
        _key_index = (earliest_idx + 1) % n_keys
        return earliest_idx


def _model_for(tier: Tier, settings: Settings) -> str:
    model = settings.llm_model_large if tier == "large" else settings.llm_model_small
    if not model:
        raise LLMConfigError(f"LLM_MODEL_{tier.upper()} is not set")
    return model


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


def _update_quota_cooldown(resp: httpx.Response, key_idx: int, tier: Tier) -> None:
    """Proactively cool down a key when Groq headers report remaining tokens below one batch."""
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
        _blocked_until[key_idx] = max(_blocked_until.get(key_idx, 0.0), now + reset_s)


async def _post(
    client: httpx.AsyncClient, keys: list[str], body: dict[str, object], tier: Tier
) -> dict[str, object]:
    """POST with rate limiting, key rotation on 429 and bounded retries. Returns the JSON body."""
    global _key_index
    n_keys = len(keys)
    err_tries = 0
    rate_tries = 0
    while True:
        key_idx = await _acquire_key(n_keys)
        async with _key_sem(key_idx, tier):
            await _bucket_for(key_idx, tier).acquire()
            key = keys[key_idx]
            start = time.monotonic()
            try:
                resp = await client.post(
                    GROQ_URL,
                    json=body,
                    headers={"Authorization": f"Bearer {key}"},
                    timeout=TIMEOUT,
                )
            except httpx.TransportError as exc:
                err_tries += 1
                reason = f"{type(exc).__name__}"
                status: int | None = None
            else:
                status = resp.status_code
                if status < 400:
                    _update_quota_cooldown(resp, key_idx, tier)
                    try:
                        data = resp.json()
                    except json.JSONDecodeError as exc:
                        raise LLMRequestError("Groq returned a non-JSON body", status) from exc
                    if not isinstance(data, dict):
                        raise LLMRequestError("Groq returned a non-object body", status)
                    ms = int((time.monotonic() - start) * 1000)
                    tokens = _content_and_tokens(data)[1]
                    log.info(
                        "llm call tier=%s tokens=%s ms=%d attempt=%d",
                        tier,
                        tokens,
                        ms,
                        err_tries + rate_tries + 1,
                    )
                    return data
                reason = f"HTTP {status}"
                if status == 429:
                    rate_tries += 1
                    wait = _retry_after(resp) or _parse_duration_s(
                        resp.headers.get("x-ratelimit-reset-tokens")
                    )
                    now = time.monotonic()
                    cooldown = wait if wait is not None else _backoff(rate_tries)
                    _blocked_until[key_idx] = max(_blocked_until.get(key_idx, 0.0), now + cooldown)
                    if rate_tries >= MAX_429_TRIES:
                        raise LLMRequestError(
                            f"Groq failed after {MAX_429_TRIES} rate-limit tries: {reason}", status
                        )
                    if any(_blocked_until.get(i, 0.0) <= now for i in range(n_keys)):
                        log.warning(
                            "llm retry tier=%s reason=%s attempt=%d wait_s=0.0",
                            tier,
                            reason,
                            rate_tries,
                        )
                        continue
                    earliest_idx = min(range(n_keys), key=lambda i: _blocked_until[i])
                    target = _blocked_until[earliest_idx]
                    delay = max(0.0, target - now)
                    log.warning(
                        "llm retry tier=%s reason=%s attempt=%d wait_s=%.1f",
                        tier,
                        reason,
                        rate_tries,
                        delay,
                    )
                    await _sleep(delay)
                    if _blocked_until.get(earliest_idx, 0.0) <= target:
                        _blocked_until.pop(earliest_idx, None)
                    _key_index = earliest_idx
                    continue
                if status < 500:
                    if status == 400 and _error_code(resp) == "json_validate_failed":
                        raise _JSONValidateFailed("Groq json_validate_failed", status)
                    raise LLMRequestError(f"Groq returned HTTP {status}", status)
                err_tries += 1
        if err_tries >= MAX_TRIES:
            raise LLMRequestError(f"Groq failed after {MAX_TRIES} tries: {reason}", status)
        delay = _backoff(err_tries)
        log.warning(
            "llm retry tier=%s reason=%s attempt=%d wait_s=%.1f", tier, reason, err_tries, delay
        )
        await _sleep(delay)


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
    """
    settings = settings or get_settings()
    keys = settings.groq_api_keys
    if not keys:
        raise LLMConfigError("no GROQ_API_KEY_1 / GROQ_API_KEY_2 configured")
    body: dict[str, object] = {
        "model": _model_for(model, settings),
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "response_format": {"type": "json_object"},
        "temperature": TEMPERATURE,
    }
    total = 0
    error = ""
    for _ in range(2):
        try:
            data = await _post(client, keys, body, model)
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
