"""Shared contracts: API bodies, LLM JSON, and pipeline domain models.

Only the main session edits this file. Web types in `web/lib/api.ts` mirror the API section.
"""

import unicodedata
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MAX_INPUT_CHARS = 20_000
MAX_TOPICS = 40  # hard v0 cap (PRD §6 F3); config.max_topics may lower it, never raise it
_ALLOWED_TEXT_CONTROLS = frozenset("\n\r\t")
_YOUTUBE_URL_PREFIXES = ("https://www.youtube.com/", "https://youtu.be/")
_YTIMG_PREFIX = "https://i.ytimg.com/"

TopicId = Annotated[str, Field(min_length=1, max_length=64)]

Level = Literal["beginner", "interview", "deep"]
Language = Literal["en", "hi", "both"]
JobStatus = Literal["queued", "searching", "fetching", "tagging", "optimizing", "done", "failed"]
TranscriptSource = Literal["manual", "auto", "none"]
SegmentSource = Literal["chapter", "window", "metadata"]
UncoveredReason = Literal["no candidates found", "below required depth", "over budget"]
Depth = Literal[1, 2, 3]
ProgressStatus = Literal["todo", "done", "skipped"]
PaceMode = Literal["date", "hours"]
ITEM_KEY_PATTERN = r"^[A-Za-z0-9_-]{1,64}_[0-9]{1,7}_[0-9]{1,7}$"
MAX_NOTE_CHARS = 280

REQUIRED_DEPTH: dict[Level, Depth] = {"beginner": 1, "interview": 2, "deep": 3}


def _no_control_chars(v: str) -> str:
    if any(unicodedata.category(c) == "Cc" for c in v):
        raise ValueError("control characters are not allowed")
    return v


def _no_control_chars_multiline(v: str) -> str:
    if any(unicodedata.category(c) == "Cc" and c not in _ALLOWED_TEXT_CONTROLS for c in v):
        raise ValueError("control characters are not allowed")
    return v


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


# --------------------------------------------------------------------------- API


class TopicOut(_Strict):
    topic_id: TopicId
    name: str


class ModuleOut(_Strict):
    name: str
    topics: list[TopicOut]


class PlanCreate(_Strict):
    """POST /plans"""

    text: str = Field(min_length=1, max_length=MAX_INPUT_CHARS)
    level: Level
    language: Language
    budget_hours: float | None = Field(default=None, gt=0, le=1000)

    _clean_text = field_validator("text")(_no_control_chars_multiline)


class PlanOut(_Strict):
    """Response of POST /plans and GET /plans/{id}."""

    plan_id: str
    title: str
    level: Level
    language: Language
    budget_hours: float | None
    modules: list[ModuleOut]


class PlanSummary(_Strict):
    """Response item of GET /plans."""

    plan_id: str
    title: str
    level: Level
    language: Language
    budget_hours: float | None
    created_at: str
    has_result: bool
    progress: "ProgressSummary | None" = None


class TopicIn(_Strict):
    """`topic_id` is None for a topic the user added in the review step."""

    topic_id: str | None = Field(default=None, pattern=r"^[a-z0-9-]{1,64}$")
    name: str = Field(min_length=1, max_length=200)

    _single_line = field_validator("name")(_no_control_chars)


class ModuleIn(_Strict):
    name: str = Field(min_length=1, max_length=200)
    topics: list[TopicIn] = Field(min_length=1)

    _single_line = field_validator("name")(_no_control_chars)


class TopicsUpdate(_Strict):
    """PUT /plans/{id}/topics. Replaces the whole topic tree."""

    modules: list[ModuleIn] = Field(min_length=1)

    @model_validator(mode="after")
    def _cap_topics(self) -> "TopicsUpdate":
        total = sum(len(m.topics) for m in self.modules)
        if total > MAX_TOPICS:
            raise ValueError(f"{total} topics; the limit is {MAX_TOPICS}. Trim or split the plan.")
        return self


class Ok(_Strict):
    ok: bool = True


class RunOut(_Strict):
    """POST /plans/{id}/run"""

    job_id: str


class JobOut(_Strict):
    """GET /jobs/{id}. `progress` is 0-100."""

    job_id: str
    plan_id: str
    status: JobStatus
    progress: int = Field(ge=0, le=100)
    message: str
    quota_units: int
    llm_tokens: int


class TopicRef(_Strict):
    topic_id: TopicId
    name: str
    depth: Depth


class ResultItem(_Strict):
    video_id: str
    title: str
    channel: str
    thumbnail: str
    start_s: int
    end_s: int
    url: str
    topics: list[TopicRef]
    reason: str

    @field_validator("url")
    @classmethod
    def _valid_url(cls, v: str) -> str:
        if not v.startswith(_YOUTUBE_URL_PREFIXES):
            raise ValueError("url must be a YouTube HTTPS URL")
        return v

    @field_validator("thumbnail")
    @classmethod
    def _valid_thumbnail(cls, v: str) -> str:
        if not v.startswith(_YTIMG_PREFIX):
            raise ValueError("thumbnail must be an i.ytimg.com HTTPS URL")
        return v


class UncoveredTopic(_Strict):
    topic_id: TopicId
    name: str
    module: str
    reason: UncoveredReason


class Coverage(_Strict):
    covered: int
    total: int


class ItemProgress(_Strict):
    """Progress on one result item. `item_key` is `{video_id}_{start_s}_{end_s}`."""

    item_key: str
    status: ProgressStatus
    minutes_spent: int | None = None
    note: str | None = None
    position_s: int | None = None  # resume point inside the range (partly watched)
    done_at: str | None = None  # when done, or when minutes were last logged on a todo item


class ProgressUpdate(_Strict):
    """PUT /plans/{id}/progress/{item_key}.

    Done without minutes = minutes already logged + the rest of the range's video length.
    Todo with minutes adds them to the item (a finished part of a split range).
    """

    status: ProgressStatus
    minutes_spent: int | None = Field(default=None, ge=1, le=1440)
    note: str | None = Field(default=None, max_length=MAX_NOTE_CHARS)
    position_s: int | None = Field(default=None, ge=0, le=86_400)

    _single_line = field_validator("note")(_no_control_chars)


class Calibration(_Strict):
    """Per-user ratio of actual study minutes to video minutes."""

    ratio: float
    samples: int


class ProgressSummary(_Strict):
    items_total: int
    items_done: int
    items_skipped: int
    planned_minutes: int  # video minutes of all items
    remaining_minutes: int  # video minutes of todo items
    realistic_remaining_minutes: int  # remaining x calibration ratio
    realistic_total_minutes: int  # planned x calibration ratio


class ProgressSaved(_Strict):
    progress: ItemProgress
    summary: ProgressSummary
    calibration: Calibration


class ResultOut(_Strict):
    """GET /plans/{id}/result"""

    items: list[ResultItem]
    uncovered: list[UncoveredTopic]
    total_minutes: int
    coverage: Coverage
    progress: list[ItemProgress] = []
    summary: ProgressSummary | None = None
    calibration: Calibration | None = None
    warnings: list[str] = []  # job-level notices, e.g. blocked transcripts


class SchedulePace(_Strict):
    """PUT /plans/{id}/schedule. Days of week: 0 = Monday ... 6 = Sunday."""

    mode: PaceMode
    target_date: date | None = None
    hours_per_week: float | None = Field(default=None, gt=0, le=80)
    study_days: list[Annotated[int, Field(ge=0, le=6)]] = Field(
        default_factory=lambda: [0, 1, 2, 3, 4], min_length=1, max_length=7
    )
    session_minutes: int = Field(default=45, ge=20, le=240)

    @model_validator(mode="after")
    def _check_mode(self) -> "SchedulePace":
        self.study_days = sorted(set(self.study_days))
        if self.mode == "date":
            if self.target_date is None:
                raise ValueError("target_date is required when pacing by date")
            self.hours_per_week = None
        else:
            if self.hours_per_week is None:
                raise ValueError("hours_per_week is required when pacing by hours")
            if self.hours_per_week * 60 / len(self.study_days) < 20:
                raise ValueError("hours per week must allow at least 20 minutes per study day")
            self.target_date = None
        return self


class SchedulePart(_Strict):
    item_key: str
    item_index: int  # 0-based position in the result
    range_start_s: int  # the whole item's range, for resume positions
    range_end_s: int
    title: str
    channel: str
    url: str  # opens the video at this part's start
    start_s: int
    end_s: int
    minutes: int  # realistic minutes
    part: int
    parts: int
    overdue: bool


class ScheduleDay(_Strict):
    date: str
    minutes: int
    parts: list[SchedulePart]


class ScheduleOut(_Strict):
    """GET/PUT /plans/{id}/schedule. Recomputed from current progress on every read."""

    pace: SchedulePace | None
    today: str
    days: list[ScheduleDay]
    daily_minutes: int
    weekly_minutes: int
    finish_date: str | None
    feasible: bool
    warning: str | None
    overdue_count: int


class TodayEntry(_Strict):
    plan_id: str
    plan_title: str
    part: SchedulePart


class WeekStat(_Strict):
    week_start: str
    target_minutes: int
    done_minutes: int


class TodayOut(_Strict):
    """GET /today: today's sessions across all plans with a pace."""

    date: str
    entries: list[TodayEntry]
    week: WeekStat


PlanSummary.model_rebuild()


class HealthOut(_Strict):
    ok: bool
    quota_used_today: int


# --------------------------------------------------------------------------- LLM JSON
# Validated output of the LLM. Extra keys are ignored (models add chatter); types are not.


class _LLM(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


class ParsedModule(_LLM):
    name: str = Field(min_length=1, max_length=200)
    topics: list[str] = Field(min_length=1)

    _single_line = field_validator("name")(_no_control_chars)

    @field_validator("topics")
    @classmethod
    def _non_empty(cls, v: list[str]) -> list[str]:
        cleaned = [t.strip() for t in v if t.strip()]
        if any(len(t) > 200 for t in cleaned):
            raise ValueError("topic too long")
        if not cleaned:
            raise ValueError("module has no topics")
        for t in cleaned:
            _no_control_chars(t)
        return cleaned


class ParsedPlan(_LLM):
    """Plan parser output (PRD §6 F3)."""

    title: str = Field(min_length=1, max_length=200)
    modules: list[ParsedModule] = Field(min_length=1)

    _single_line = field_validator("title")(_no_control_chars)


class LLMTag(_LLM):
    topic_id: TopicId
    depth: Depth
    confidence: float = Field(ge=0, le=1)


class LLMSegmentTags(_LLM):
    segment_id: str
    tags: list[LLMTag]


class LLMTagBatch(_LLM):
    """Tagger output for one batch. JSON mode needs an object at the top level."""

    segments: list[LLMSegmentTags]


# --------------------------------------------------------------------------- Pipeline domain
# Plain data passed between stages. Stages never touch the DB (docs/CLAUDE.md §5.1).


class Topic(_Strict):
    topic_id: TopicId
    module: str
    name: str
    position: int  # 0-based syllabus order across the whole plan
    required_depth: Depth


class Video(_Strict):
    id: str
    title: str
    channel_id: str
    channel_title: str
    duration_s: int
    views: int
    likes: int
    published_at: str | None  # ISO-8601 from the API
    description: str
    has_transcript: bool = False


class TranscriptLine(_Strict):
    start_s: float
    duration_s: float
    text: str


class Transcript(_Strict):
    video_id: str
    language: str | None
    source: TranscriptSource
    lines: list[TranscriptLine]
    blocked: bool = False  # YouTube refused the server IP (not "no transcript exists")


class Segment(_Strict):
    """`id` is `{video_id}_{index:02d}`."""

    id: str
    video_id: str
    start_s: int
    end_s: int
    text: str
    source: SegmentSource


class Tag(_Strict):
    segment_id: str
    topic_id: TopicId
    depth: Depth
    confidence: float = Field(ge=0, le=1)


class PlannedRange(_Strict):
    """One output range of the optimizer, before titles and reasons are attached."""

    video_id: str
    start_s: int
    end_s: int
    topics: list[TopicRef]


class CoverResult(_Strict):
    ranges: list[PlannedRange]  # pruned, merged, in syllabus order
    uncovered: list[UncoveredTopic]


# --------------------------------------------------------------- API: integrations

_TZ_PATTERN = r"^[A-Za-z][A-Za-z0-9_+\-]*(/[A-Za-z0-9_+\-]+){0,2}$"
MinuteOfDay = Annotated[int, Field(ge=0, le=1439)]
SyncStatus = Literal["pending", "ok", "failed"]
PushAction = Literal["done", "snooze", "skip"]


class UserPrefs(_Strict):
    """Reminder and calendar preferences (minutes after local midnight)."""

    timezone: str = Field(default="UTC", min_length=1, max_length=64, pattern=_TZ_PATTERN)
    window_start: MinuteOfDay = 18 * 60
    window_end: MinuteOfDay = 22 * 60
    quiet_start: MinuteOfDay = 23 * 60
    quiet_end: MinuteOfDay = 8 * 60
    max_push_per_day: int = Field(default=3, ge=0, le=20)

    @field_validator("timezone")
    @classmethod
    def _known_zone(cls, v: str) -> str:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

        try:
            ZoneInfo(v)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("unknown time zone") from exc
        return v

    @model_validator(mode="after")
    def _window_not_empty(self) -> "UserPrefs":
        if self.window_start == self.window_end:
            raise ValueError("the study window needs a start different from its end")
        return self


class GoogleStatus(_Strict):
    configured: bool
    connected: bool
    sync_status: SyncStatus | None = None
    sync_error: str | None = None
    last_sync_at: str | None = None


class PushStatus(_Strict):
    configured: bool
    public_key: str | None = None
    subscriptions: int = 0


class SessionOut(_Strict):
    session_key: str
    plan_id: str
    plan_title: str
    title: str
    url: str
    start_at: str
    end_at: str


class IntegrationsOut(_Strict):
    """GET /me/integrations"""

    google: GoogleStatus
    push: PushStatus
    prefs: UserPrefs
    upcoming: list[SessionOut]


class ConnectOut(_Strict):
    url: str


class DisconnectIn(_Strict):
    delete_events: bool = False


class PushKeys(_Strict):
    p256dh: str = Field(min_length=1, max_length=256, pattern=r"^[A-Za-z0-9_\-=]+$")
    auth: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_\-=]+$")


class PushSubscriptionIn(_Strict):
    endpoint: str = Field(min_length=12, max_length=2048, pattern=r"^https://[^\s]+$")
    keys: PushKeys


class PushUnsubscribeIn(_Strict):
    endpoint: str = Field(min_length=12, max_length=2048, pattern=r"^https://[^\s]+$")


class PushActionIn(_Strict):
    token: str = Field(min_length=10, max_length=2048)
    action: PushAction


class PushActionOut(_Strict):
    ok: bool = True
    action: PushAction
