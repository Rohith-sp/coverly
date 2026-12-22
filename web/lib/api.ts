// Single place for fetch calls. Types mirror api/schemas.py (API section).
import { getAccessToken } from "#supabase-token";

export const MAX_INPUT_CHARS = 20_000;
export const MAX_TOPICS = 40;

export type Level = "beginner" | "interview" | "deep";
export type Language = "en" | "hi" | "both";
export type JobStatus =
  | "queued"
  | "searching"
  | "fetching"
  | "tagging"
  | "optimizing"
  | "done"
  | "failed";
export type Depth = 1 | 2 | 3;
export type UncoveredReason =
  "no candidates found" | "below required depth" | "over budget";

export interface PlanCreate {
  text: string;
  level: Level;
  language: Language;
  budget_hours?: number | null;
}

export interface TopicOut {
  topic_id: string;
  name: string;
}

export interface ModuleOut {
  name: string;
  topics: TopicOut[];
}

export interface PlanOut {
  plan_id: string;
  title: string;
  level: Level;
  language: Language;
  budget_hours: number | null;
  modules: ModuleOut[];
}

export interface PlanSummary {
  plan_id: string;
  title: string;
  level: Level;
  language: Language;
  budget_hours: number | null;
  created_at: string;
  has_result: boolean;
  progress?: ProgressSummary | null;
}

export interface TopicIn {
  topic_id?: string | null;
  name: string;
}

export interface ModuleIn {
  name: string;
  topics: TopicIn[];
}

export interface TopicsUpdate {
  modules: ModuleIn[];
}

export interface Ok {
  ok: boolean;
}

export interface RunOut {
  job_id: string;
}

export interface JobOut {
  job_id: string;
  plan_id: string;
  status: JobStatus;
  progress: number;
  message: string;
  quota_units: number;
  llm_tokens: number;
}

export interface TopicRef {
  topic_id: string;
  name: string;
  depth: Depth;
}

export interface ResultItem {
  video_id: string;
  title: string;
  channel: string;
  thumbnail: string;
  start_s: number;
  end_s: number;
  url: string;
  topics: TopicRef[];
  reason: string;
}

export interface UncoveredTopic {
  topic_id: string;
  name: string;
  module: string;
  reason: UncoveredReason;
}

export interface Coverage {
  covered: number;
  total: number;
}

export type ProgressStatus = "todo" | "done" | "skipped";
export type PaceMode = "date" | "hours";

export interface ItemProgress {
  item_key: string;
  status: ProgressStatus;
  minutes_spent: number | null;
  note: string | null;
  position_s: number | null;
  done_at: string | null;
}

export interface ProgressUpdate {
  status: ProgressStatus;
  minutes_spent?: number | null;
  note?: string | null;
  position_s?: number | null;
}

export interface Calibration {
  ratio: number;
  samples: number;
}

export interface ProgressSummary {
  items_total: number;
  items_done: number;
  items_skipped: number;
  planned_minutes: number;
  remaining_minutes: number;
  realistic_remaining_minutes: number;
  realistic_total_minutes: number;
}

export interface ProgressSaved {
  progress: ItemProgress;
  summary: ProgressSummary;
  calibration: Calibration;
}

export interface ResultOut {
  items: ResultItem[];
  uncovered: UncoveredTopic[];
  total_minutes: number;
  coverage: Coverage;
  progress?: ItemProgress[];
  summary?: ProgressSummary | null;
  calibration?: Calibration | null;
  warnings?: string[];
}

export interface SchedulePace {
  mode: PaceMode;
  target_date?: string | null;
  hours_per_week?: number | null;
  /** 0 = Monday ... 6 = Sunday */
  study_days: number[];
  session_minutes: number;
}

export interface SchedulePart {
  item_key: string;
  item_index: number;
  range_start_s: number;
  range_end_s: number;
  title: string;
  channel: string;
  url: string;
  start_s: number;
  end_s: number;
  minutes: number;
  part: number;
  parts: number;
  overdue: boolean;
}

export interface ScheduleDay {
  date: string;
  minutes: number;
  parts: SchedulePart[];
}

export interface ScheduleOut {
  pace: SchedulePace | null;
  today: string;
  days: ScheduleDay[];
  daily_minutes: number;
  weekly_minutes: number;
  finish_date: string | null;
  feasible: boolean;
  warning: string | null;
  overdue_count: number;
}

export interface TodayEntry {
  plan_id: string;
  plan_title: string;
  part: SchedulePart;
}

export interface WeekStat {
  week_start: string;
  target_minutes: number;
  done_minutes: number;
}

export interface TodayOut {
  date: string;
  entries: TodayEntry[];
  week: WeekStat;
}

export type SyncStatus = "pending" | "ok" | "failed";
export type PushAction = "done" | "snooze" | "skip";

export interface UserPrefs {
  timezone: string;
  window_start: number;
  window_end: number;
  quiet_start: number;
  quiet_end: number;
  max_push_per_day: number;
}

export interface GoogleStatus {
  configured: boolean;
  connected: boolean;
  sync_status: SyncStatus | null;
  sync_error: string | null;
  last_sync_at: string | null;
}

export interface PushStatus {
  configured: boolean;
  public_key: string | null;
  subscriptions: number;
}

export interface SessionOut {
  session_key: string;
  plan_id: string;
  plan_title: string;
  title: string;
  url: string;
  start_at: string;
  end_at: string;
}

export interface IntegrationsOut {
  google: GoogleStatus;
  push: PushStatus;
  prefs: UserPrefs;
  upcoming: SessionOut[];
}

export interface ConnectOut {
  url: string;
}

export interface PushSubscriptionIn {
  endpoint: string;
  keys: { p256dh: string; auth: string };
}

export interface HealthOut {
  ok: boolean;
  quota_used_today: number;
}

export type ApiErrorCode =
  | "quota_full_today"
  | "daily_plan_limit"
  | "too_many_concurrent_runs";

const API_ERROR_CODES: readonly string[] = [
  "quota_full_today",
  "daily_plan_limit",
  "too_many_concurrent_runs",
];

export class ApiError extends Error {
  status: number;
  code?: ApiErrorCode;
  retryAfterS?: number;
  /** Plan already running (only on too_many_concurrent_runs). */
  planId?: string;
  constructor(
    status: number,
    message: string,
    extra?: { code?: ApiErrorCode; retryAfterS?: number; planId?: string },
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = extra?.code;
    this.retryAfterS = extra?.retryAfterS;
    this.planId = extra?.planId;
  }
}

/** Sign-in URL that returns the user to `next` afterwards. */
export function loginHref(next?: string): string {
  const path =
    next ??
    (typeof window === "undefined"
      ? "/new"
      : `${window.location.pathname}${window.location.search}`);
  return `/login?next=${encodeURIComponent(path)}`;
}

function formatWait(seconds: number | undefined): string {
  if (seconds === undefined || !Number.isFinite(seconds) || seconds <= 0) {
    return "later";
  }
  if (seconds < 90) return "in a minute";
  const minutes = Math.round(seconds / 60);
  if (minutes < 90) return `in ~${minutes} min`;
  return `in ~${Math.round(seconds / 3600)} h`;
}

function friendlyMessage(
  code: ApiErrorCode,
  retryAfterS: number | undefined,
  fallback: string,
): string {
  switch (code) {
    case "quota_full_today":
      return `Today's free search quota is used up. Try again ${formatWait(retryAfterS)}.`;
    case "daily_plan_limit":
      return "You've used your 3 free plans today. Try again tomorrow.";
    case "too_many_concurrent_runs":
      return "You already have a plan running. Wait for it to finish first.";
    default:
      return fallback;
  }
}

function parseStructuredDetail(
  detail: unknown,
  retryHeader: string | null,
): { message: string; code?: ApiErrorCode; retryAfterS?: number; planId?: string } | null {
  if (!detail || typeof detail !== "object" || Array.isArray(detail)) return null;
  const d = detail as { code?: unknown; message?: unknown; retry_after_s?: unknown; plan_id?: unknown };
  const msg = typeof d.message === "string" ? d.message : "";
  const headerNum = retryHeader !== null ? Number(retryHeader) : NaN;
  const retryAfterS =
    typeof d.retry_after_s === "number"
      ? d.retry_after_s
      : Number.isFinite(headerNum)
        ? headerNum
        : undefined;
  if (typeof d.code === "string" && API_ERROR_CODES.includes(d.code)) {
    const code = d.code as ApiErrorCode;
    const planId = typeof d.plan_id === "string" ? d.plan_id : undefined;
    return { message: friendlyMessage(code, retryAfterS, msg), code, retryAfterS, planId };
  }
  if (msg) return { message: msg, retryAfterS };
  return null;
}

const DEFAULT_TIMEOUT_MS = 15_000;
const CREATE_PLAN_TIMEOUT_MS = 60_000;

function getBaseUrl(): string {
  const raw =
    typeof window === "undefined"
      ? (process.env.API_INTERNAL_URL ??
        process.env.NEXT_PUBLIC_API_URL ??
        "http://localhost:8000")
      : (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000");
  return raw.replace(/\/+$/, "");
}

function mergeSignals(
  callerSignal: AbortSignal | null | undefined,
  timeoutSignal: AbortSignal,
): { signal: AbortSignal; cleanup: () => void } {
  if (!callerSignal) {
    return { signal: timeoutSignal, cleanup: () => {} };
  }
  if ("any" in AbortSignal && typeof AbortSignal.any === "function") {
    return {
      signal: AbortSignal.any([callerSignal, timeoutSignal]),
      cleanup: () => {},
    };
  }
  const controller = new AbortController();
  const forward = (src: AbortSignal) => {
    if (!controller.signal.aborted) {
      controller.abort(src.reason);
    }
  };
  if (callerSignal.aborted) {
    forward(callerSignal);
    return { signal: controller.signal, cleanup: () => {} };
  }
  if (timeoutSignal.aborted) {
    forward(timeoutSignal);
    return { signal: controller.signal, cleanup: () => {} };
  }
  const onCallerAbort = () => forward(callerSignal);
  const onTimeoutAbort = () => forward(timeoutSignal);
  callerSignal.addEventListener("abort", onCallerAbort, { once: true });
  timeoutSignal.addEventListener("abort", onTimeoutAbort, { once: true });
  return {
    signal: controller.signal,
    cleanup: () => {
      callerSignal.removeEventListener("abort", onCallerAbort);
      timeoutSignal.removeEventListener("abort", onTimeoutAbort);
    },
  };
}

function detailToMessage(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const parts = detail.map((d) => {
      if (d && typeof d === "object" && "msg" in d) {
        const loc =
          "loc" in d && Array.isArray(d.loc)
            ? (d.loc as unknown[]).filter((p) => p !== "body").join(".")
            : "";
        const msg = String((d as { msg: unknown }).msg);
        return loc ? `${loc}: ${msg}` : msg;
      }
      return String(d);
    });
    if (parts.length) return parts.join("; ");
  }
  return fallback;
}

async function request<T>(
  path: string,
  init?: RequestInit,
  timeoutMs: number = DEFAULT_TIMEOUT_MS,
): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (!headers.has("Authorization")) {
    const token = await getAccessToken();
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
  }

  const timeoutSignal = AbortSignal.timeout(timeoutMs);
  const { signal, cleanup } = mergeSignals(init?.signal, timeoutSignal);

  let res: Response;
  try {
    res = await fetch(`${getBaseUrl()}${path}`, {
      ...init,
      cache: "no-store",
      headers,
      signal,
    });
  } catch (err) {
    if (init?.signal?.aborted) {
      throw new ApiError(0, "Request cancelled.");
    }
    if (
      timeoutSignal.aborted ||
      (err instanceof Error && err.name === "TimeoutError")
    ) {
      throw new ApiError(
        504,
        "The server took too long to respond. Please try again.",
      );
    }
    throw new ApiError(0, "Cannot reach the server. Is the API running?");
  } finally {
    cleanup();
  }

  if (!res.ok) {
    let detail: unknown;
    try {
      const parsed = (await res.json()) as { detail?: unknown };
      detail = parsed?.detail;
    } catch {
      detail = undefined;
    }
    const structured = parseStructuredDetail(detail, res.headers.get("Retry-After"));
    if (structured) {
      throw new ApiError(res.status, structured.message, {
        code: structured.code,
        retryAfterS: structured.retryAfterS,
        planId: structured.planId,
      });
    }
    throw new ApiError(
      res.status,
      detailToMessage(detail, `Request failed (${res.status})`),
    );
  }

  try {
    return (await res.json()) as T;
  } catch {
    throw new ApiError(
      res.status,
      "Server returned an unexpected non-JSON response.",
    );
  }
}

export const getHealth = (signal?: AbortSignal) =>
  request<HealthOut>("/health", { signal });

export const createPlan = (body: PlanCreate, signal?: AbortSignal) =>
  request<PlanOut>(
    "/plans",
    { method: "POST", body: JSON.stringify(body), signal },
    CREATE_PLAN_TIMEOUT_MS,
  );

export const listPlans = (signal?: AbortSignal) =>
  request<PlanSummary[]>("/plans", { signal });

export const getPlan = (id: string, signal?: AbortSignal) =>
  request<PlanOut>(`/plans/${encodeURIComponent(id)}`, { signal });

export const updateTopics = (
  id: string,
  body: TopicsUpdate,
  signal?: AbortSignal,
) =>
  request<Ok>(`/plans/${encodeURIComponent(id)}/topics`, {
    method: "PUT",
    body: JSON.stringify(body),
    signal,
  });

export const runPlan = (id: string, signal?: AbortSignal) =>
  request<RunOut>(`/plans/${encodeURIComponent(id)}/run`, {
    method: "POST",
    signal,
  });

export const getJob = (id: string, signal?: AbortSignal) =>
  request<JobOut>(`/jobs/${encodeURIComponent(id)}`, { signal });

export const getResult = (id: string, signal?: AbortSignal) =>
  request<ResultOut>(`/plans/${encodeURIComponent(id)}/result`, { signal });

/** Stable identity of a result item across re-runs (mirrors api/study.py `item_key`). */
export const itemKey = (
  item: Pick<ResultItem, "video_id" | "start_s" | "end_s">,
) => `${item.video_id}_${item.start_s}_${item.end_s}`;

/** The browser's local date and UTC offset, so the server schedules in the user's day. */
export function localDayQuery(now: Date = new Date()): string {
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `today=${y}-${m}-${d}&tz_offset=${-now.getTimezoneOffset()}`;
}

export const putProgress = (
  planId: string,
  key: string,
  body: ProgressUpdate,
  signal?: AbortSignal,
) =>
  request<ProgressSaved>(
    `/plans/${encodeURIComponent(planId)}/progress/${encodeURIComponent(key)}`,
    { method: "PUT", body: JSON.stringify(body), signal },
  );

export const getCalibration = (signal?: AbortSignal) =>
  request<Calibration>("/me/calibration", { signal });

export const resetCalibration = (signal?: AbortSignal) =>
  request<Calibration>("/me/calibration", { method: "DELETE", signal });

export const getSchedule = (planId: string, signal?: AbortSignal) =>
  request<ScheduleOut>(
    `/plans/${encodeURIComponent(planId)}/schedule?${localDayQuery()}`,
    {
      signal,
    },
  );

export const putSchedule = (
  planId: string,
  body: SchedulePace,
  signal?: AbortSignal,
) =>
  request<ScheduleOut>(
    `/plans/${encodeURIComponent(planId)}/schedule?${localDayQuery()}`,
    {
      method: "PUT",
      body: JSON.stringify(body),
      signal,
    },
  );

export const deleteSchedule = (planId: string, signal?: AbortSignal) =>
  request<Ok>(`/plans/${encodeURIComponent(planId)}/schedule`, {
    method: "DELETE",
    signal,
  });

export const getToday = (signal?: AbortSignal) =>
  request<TodayOut>(`/today?${localDayQuery()}`, { signal });

export const getIntegrations = (signal?: AbortSignal) =>
  request<IntegrationsOut>("/me/integrations", { signal });

export const putPrefs = (body: UserPrefs, signal?: AbortSignal) =>
  request<UserPrefs>("/me/prefs", {
    method: "PUT",
    body: JSON.stringify(body),
    signal,
  });

export const connectGoogle = (signal?: AbortSignal) =>
  request<ConnectOut>("/integrations/google/connect", {
    method: "POST",
    signal,
  });

export const retryGoogleSync = (signal?: AbortSignal) =>
  request<Ok>("/integrations/google/sync", { method: "POST", signal });

export const disconnectGoogle = (deleteEvents: boolean, signal?: AbortSignal) =>
  request<Ok>("/integrations/google/disconnect", {
    method: "POST",
    body: JSON.stringify({ delete_events: deleteEvents }),
    signal,
  });

export const subscribePush = (body: PushSubscriptionIn, signal?: AbortSignal) =>
  request<Ok>("/push/subscriptions", {
    method: "POST",
    body: JSON.stringify(body),
    signal,
  });

export const unsubscribePush = (endpoint: string, signal?: AbortSignal) =>
  request<Ok>("/push/unsubscribe", {
    method: "POST",
    body: JSON.stringify({ endpoint }),
    signal,
  });

export const testPush = (signal?: AbortSignal) =>
  request<Ok>("/push/test", { method: "POST", signal });

/** Base URL of the API, as the service worker needs it for notification actions. */
export const apiBaseUrl = (): string => getBaseUrl();
