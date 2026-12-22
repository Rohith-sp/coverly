"use client";

import { Suspense, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { ApiError, getJob, loginHref, type JobOut, type JobStatus } from "@/lib/api";
import { ErrorBox } from "@/components/ErrorBox";
import { Loading } from "@/components/Loading";
import { StepIndicator } from "@/components/StepIndicator";
import { btn2Cls, btnCls, cardCls, h1Cls } from "@/components/ui";

const STAGES: ReadonlyArray<{ status: JobStatus; label: string; hint: string }> = [
  { status: "queued", label: "Queued", hint: "Waiting for a free worker." },
  { status: "searching", label: "Searching", hint: "Finding candidate videos for each topic." },
  { status: "fetching", label: "Reading", hint: "Fetching transcripts and chapter markers." },
  { status: "tagging", label: "Matching", hint: "Checking which topics each segment really covers, and how deeply." },
  { status: "optimizing", label: "Optimizing", hint: "Choosing the fewest ranges that cover everything." },
];

function fmtClock(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

const BASE_POLL_MS = 1500;
const MAX_IDLE_POLL_MS = 5000;
const MAX_BACKOFF_MS = 16000;
const MAX_CONSECUTIVE_ERRORS = 5;

function RecoveryActions({
  planId,
  onRetry,
}: {
  planId: string;
  onRetry?: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2.5 pt-1">
      {onRetry && (
        <button type="button" onClick={onRetry} className={btnCls}>
          Retry polling
        </button>
      )}
      <Link href={`/plans/${planId}/review`} className={btn2Cls}>
        Back to review
      </Link>
      <Link href="/new" className={btn2Cls}>
        Start new plan
      </Link>
    </div>
  );
}

function RunProgress() {
  const { id } = useParams<{ id: string }>();
  const job = useSearchParams().get("job");
  const router = useRouter();

  const [data, setData] = useState<JobOut | null>(null);
  const [transientError, setTransientError] = useState<string | null>(null);
  const [fatalError, setFatalError] = useState<string | null>(null);
  const [retryEpoch, setRetryEpoch] = useState(0);
  const [elapsed, setElapsed] = useState(0);
  const startedAt = useRef<number | null>(null);
  const finished = data?.status === "done" || data?.status === "failed";

  // Elapsed clock; stops when the job ends.
  useEffect(() => {
    if (!job || finished) return;
    if (startedAt.current === null) startedAt.current = Date.now();
    const t = setInterval(() => {
      setElapsed((Date.now() - (startedAt.current ?? Date.now())) / 1000);
    }, 1000);
    return () => clearInterval(t);
  }, [job, finished]);

  useEffect(() => {
    if (!job) return;

    let alive = true;
    let stopped = false;
    let inFlight = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let controller: AbortController | null = null;
    let consecutiveErrors = 0;
    let prefetched = false;
    let idleTicks = 0;
    let last = "";

    const clearTimer = () => {
      if (timer !== undefined) {
        clearTimeout(timer);
        timer = undefined;
      }
    };

    const scheduleNext = (delayMs: number) => {
      clearTimer();
      if (!alive || stopped || document.hidden) return;
      timer = setTimeout(() => {
        void tick();
      }, delayMs);
    };

    const tick = async () => {
      if (!alive || stopped || inFlight || document.hidden) return;
      inFlight = true;
      controller = new AbortController();

      try {
        const j = await getJob(job, controller.signal);
        if (!alive) return;

        consecutiveErrors = 0;
        const sig = `${j.status}|${j.progress}|${j.message}`;
        idleTicks = sig === last ? idleTicks + 1 : 0;
        last = sig;
        setData(j);
        setTransientError(null);
        setFatalError(null);

        if (!prefetched && (j.progress >= 80 || j.status === "optimizing")) {
          prefetched = true;
          router.prefetch(`/plans/${id}`);
        }

        if (j.status === "done") {
          stopped = true;
          router.replace(`/plans/${id}`);
          return;
        }

        if (j.status === "failed") {
          stopped = true;
          return;
        }

        scheduleNext(Math.min(BASE_POLL_MS * 1.35 ** idleTicks, MAX_IDLE_POLL_MS));
      } catch (err) {
        if (!alive || controller.signal.aborted) return;

        if (err instanceof ApiError && err.status === 401) {
          stopped = true;
          window.location.assign(loginHref(window.location.pathname + window.location.search));
          return;
        }

        if (err instanceof ApiError && err.status >= 400 && err.status < 500) {
          stopped = true;
          setFatalError(err.message);
          return;
        }

        consecutiveErrors += 1;
        const msg = err instanceof Error ? err.message : "Failed to check job status.";
        if (consecutiveErrors >= MAX_CONSECUTIVE_ERRORS) {
          stopped = true;
          setTransientError(null);
          setFatalError(`${msg} Stopped polling after ${MAX_CONSECUTIVE_ERRORS} failed attempts.`);
          return;
        }

        const backoffMs = Math.min(BASE_POLL_MS * 2 ** consecutiveErrors, MAX_BACKOFF_MS);
        setTransientError(`${msg} Retrying in ${Math.round(backoffMs / 1000)}s...`);
        scheduleNext(backoffMs);
      } finally {
        inFlight = false;
      }
    };

    const onVisibilityChange = () => {
      if (document.hidden) {
        clearTimer();
      } else if (alive && !stopped) {
        clearTimer();
        void tick();
      }
    };

    document.addEventListener("visibilitychange", onVisibilityChange);
    if (!document.hidden) {
      void tick();
    }

    return () => {
      alive = false;
      stopped = true;
      clearTimer();
      controller?.abort();
      document.removeEventListener("visibilitychange", onVisibilityChange);
    };
  }, [job, id, router, retryEpoch]);

  const planStep = (
    <StepIndicator current={3} planId={id} running={!data || (data.status !== "done" && data.status !== "failed")} />
  );

  if (!job) {
    return (
      <div className="mx-auto max-w-3xl space-y-8">
        {planStep}
        <ErrorBox title="No active run" message="No run was specified for this plan. Start one from the review page.">
          <RecoveryActions planId={id} />
        </ErrorBox>
      </div>
    );
  }

  if (fatalError && !data) {
    return (
      <div className="mx-auto max-w-3xl space-y-8">
        {planStep}
        <ErrorBox title="Could not track progress" message={fatalError}>
          <RecoveryActions
            planId={id}
            onRetry={() => {
              setFatalError(null);
              setTransientError(null);
              setRetryEpoch((n) => n + 1);
            }}
          />
        </ErrorBox>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="mx-auto max-w-3xl space-y-8">
        {planStep}
        <div className={`${cardCls} space-y-4 p-6`}>
          <Loading label="Connecting to the pipeline..." />
          <div className="skeleton h-3 w-full" />
          {transientError && <p className="text-xs text-warn">{transientError}</p>}
        </div>
      </div>
    );
  }

  const stageIdx = STAGES.findIndex((s) => s.status === data.status);
  const activeStage = STAGES[stageIdx];
  const isFailed = data.status === "failed";
  const isDone = data.status === "done";
  const progressValue = Math.max(0, Math.min(100, Math.round(data.progress)));
  const etaSeconds =
    !isFailed && !isDone && progressValue >= 8 && elapsed >= 8
      ? (elapsed * (100 - progressValue)) / progressValue
      : null;

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      {planStep}

      <div className="space-y-2">
        <h1 className={h1Cls}>
          {isFailed ? "The run stopped" : isDone ? "Your plan is ready" : "Building your watch plan"}
        </h1>
        <p className="text-sm leading-relaxed text-ink-2">
          {isFailed
            ? "Nothing was lost. Your topics are saved, so you can adjust them and run again."
            : activeStage?.hint ?? "Working through your syllabus."}
        </p>
      </div>

      <div className={`${cardCls} space-y-7 p-5 sm:p-7`}>
        <div className="space-y-3">
          <div className="flex items-baseline justify-between gap-3">
            <p
              aria-live="polite"
              aria-atomic="true"
              className="min-w-0 flex-1 truncate text-sm font-medium text-ink"
            >
              {data.message || activeStage?.label || "Working..."}
            </p>
            <span className="font-display text-3xl font-semibold tabular-nums text-ink">
              {progressValue}
              <span className="text-lg text-ink-3">%</span>
            </span>
          </div>
          <div
            role="progressbar"
            aria-valuenow={progressValue}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Run progress"
            className="h-2.5 w-full overflow-hidden rounded-full bg-surface-2"
          >
            <div
              className={`h-full rounded-full transition-[width] duration-700 ease-out ${
                isFailed ? "bg-bad" : isDone ? "bg-ok" : "bg-accent bar-active"
              }`}
              style={{ width: `${progressValue}%` }}
            />
          </div>
          <div className="flex justify-between text-xs tabular-nums text-ink-3">
            <span>Elapsed {fmtClock(elapsed)}</span>
            <span>
              {etaSeconds !== null
                ? `About ${etaSeconds < 60 ? "under a minute" : `${Math.round(etaSeconds / 60)} min`} left`
                : isDone || isFailed
                  ? ""
                  : "Usually 1 to 3 minutes"}
            </span>
          </div>
        </div>

        <ol className="grid grid-cols-1 gap-2 sm:grid-cols-5" aria-label="Pipeline stages">
          {STAGES.map((stage, idx) => {
            const isCurrent = stage.status === data.status;
            const stageDone = isDone || (stageIdx >= 0 && idx < stageIdx);
            return (
              <li
                key={stage.status}
                aria-current={isCurrent ? "step" : undefined}
                className={`flex items-center gap-2 rounded-xl border px-3 py-2.5 text-xs font-semibold transition-colors ${
                  isCurrent && !isFailed
                    ? "border-accent-line bg-accent-soft text-accent"
                    : stageDone
                      ? "border-ok-line bg-ok-soft text-ok"
                      : "border-line bg-surface-2/60 text-ink-3"
                }`}
              >
                <span
                  aria-hidden="true"
                  className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] ${
                    isCurrent && !isFailed
                      ? "bg-accent text-accent-ink"
                      : stageDone
                        ? "bg-ok text-bg"
                        : "bg-line text-ink-3"
                  }`}
                >
                  {stageDone ? "✓" : isCurrent && !isFailed ? <span className="h-1.5 w-1.5 animate-beat rounded-full bg-accent-ink" /> : idx + 1}
                </span>
                <span className="truncate">{stage.label}</span>
                <span className="sr-only">{stageDone ? "done" : isCurrent ? "in progress" : "pending"}</span>
              </li>
            );
          })}
        </ol>

        <dl className="grid grid-cols-2 gap-3 border-t border-line pt-5">
          <div className="rounded-xl bg-surface-2/70 px-4 py-3">
            <dt className="text-[11px] font-semibold uppercase tracking-wider text-ink-3">YouTube quota</dt>
            <dd className="mt-0.5 text-base font-semibold tabular-nums text-ink">
              {data.quota_units.toLocaleString()} <span className="text-xs font-normal text-ink-3">units</span>
            </dd>
          </div>
          <div className="rounded-xl bg-surface-2/70 px-4 py-3">
            <dt className="text-[11px] font-semibold uppercase tracking-wider text-ink-3">LLM tokens</dt>
            <dd className="mt-0.5 text-base font-semibold tabular-nums text-ink">
              {data.llm_tokens.toLocaleString()}
            </dd>
          </div>
        </dl>
      </div>

      {transientError && <ErrorBox tone="warn" message={transientError} />}

      {fatalError && (
        <ErrorBox title="Stopped checking progress" message={fatalError}>
          <RecoveryActions
            planId={id}
            onRetry={() => {
              setFatalError(null);
              setTransientError(null);
              setRetryEpoch((n) => n + 1);
            }}
          />
        </ErrorBox>
      )}

      {isFailed && (
        <ErrorBox title="Video search failed" message={data.message || "The pipeline job failed."}>
          <RecoveryActions planId={id} />
        </ErrorBox>
      )}
    </div>
  );
}

export default function RunPage() {
  return (
    <Suspense fallback={<Loading label="Loading progress..." />}>
      <RunProgress />
    </Suspense>
  );
}
