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
export type UncoveredReason = "no candidates found" | "below required depth" | "over budget";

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

export interface ResultOut {
  items: ResultItem[];
  uncovered: UncoveredTopic[];
  total_minutes: number;
  coverage: Coverage;
}

export interface HealthOut {
  ok: boolean;
  quota_used_today: number;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

const DEFAULT_TIMEOUT_MS = 15_000;
const CREATE_PLAN_TIMEOUT_MS = 60_000;

function getBaseUrl(): string {
  const raw =
    typeof window === "undefined"
      ? (process.env.API_INTERNAL_URL ?? process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000")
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
    return { signal: AbortSignal.any([callerSignal, timeoutSignal]), cleanup: () => {} };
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
    if (timeoutSignal.aborted || (err instanceof Error && err.name === "TimeoutError")) {
      throw new ApiError(504, "The server took too long to respond. Please try again.");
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
    throw new ApiError(res.status, detailToMessage(detail, `Request failed (${res.status})`));
  }

  try {
    return (await res.json()) as T;
  } catch {
    throw new ApiError(res.status, "Server returned an unexpected non-JSON response.");
  }
}

export const getHealth = (signal?: AbortSignal) => request<HealthOut>("/health", { signal });

export const createPlan = (body: PlanCreate, signal?: AbortSignal) =>
  request<PlanOut>(
    "/plans",
    { method: "POST", body: JSON.stringify(body), signal },
    CREATE_PLAN_TIMEOUT_MS,
  );

export const listPlans = (signal?: AbortSignal) => request<PlanSummary[]>("/plans", { signal });

export const getPlan = (id: string, signal?: AbortSignal) =>
  request<PlanOut>(`/plans/${encodeURIComponent(id)}`, { signal });

export const updateTopics = (id: string, body: TopicsUpdate, signal?: AbortSignal) =>
  request<Ok>(`/plans/${encodeURIComponent(id)}/topics`, {
    method: "PUT",
    body: JSON.stringify(body),
    signal,
  });

export const runPlan = (id: string, signal?: AbortSignal) =>
  request<RunOut>(`/plans/${encodeURIComponent(id)}/run`, { method: "POST", signal });

export const getJob = (id: string, signal?: AbortSignal) =>
  request<JobOut>(`/jobs/${encodeURIComponent(id)}`, { signal });

export const getResult = (id: string, signal?: AbortSignal) =>
  request<ResultOut>(`/plans/${encodeURIComponent(id)}/result`, { signal });
