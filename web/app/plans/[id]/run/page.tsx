"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { ApiError, getJob, type JobOut, type JobStatus } from "@/lib/api";
import { ErrorBox } from "@/components/ErrorBox";
import { Loading } from "@/components/Loading";
import { StepIndicator } from "@/components/StepIndicator";
import { btn2Cls, btnCls, cardCls } from "@/components/ui";

const STAGES: ReadonlyArray<{ status: JobStatus; label: string; hint: string }> = [
  { status: "queued", label: "Queued", hint: "Waiting to start" },
  { status: "searching", label: "Searching", hint: "Finding YouTube candidates" },
  { status: "fetching", label: "Fetching", hint: "Reading captions & chapters" },
  { status: "tagging", label: "Tagging", hint: "Scoring topic depth" },
  { status: "optimizing", label: "Optimizing", hint: "Computing shortest watch plan" },
];

const BASE_POLL_MS = 2000;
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
    <div className="flex flex-wrap items-center gap-3 pt-1">
      {onRetry && (
        <button type="button" onClick={onRetry} className={btnCls}>
          Retry polling
        </button>
      )}
      <Link href={`/plans/${planId}/review`} className={btn2Cls}>
        Back to review
      </Link>
      <Link href="/" className={btn2Cls}>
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

  useEffect(() => {
    if (!job) return;

    let alive = true;
    let stopped = false;
    let inFlight = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let controller: AbortController | null = null;
    let consecutiveErrors = 0;
    let prefetched = false;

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
        setData(j);
        setTransientError(null);
        setFatalError(null);

        if (!prefetched && (j.progress >= 80 || j.status === "optimizing")) {
          prefetched = true;
          router.prefetch(`/plans/${id}`);
        }

        if (j.status === "done") {
          stopped = true;
          router.push(`/plans/${id}`);
          return;
        }

        if (j.status === "failed") {
          stopped = true;
          return;
        }

        scheduleNext(BASE_POLL_MS);
      } catch (err) {
        if (!alive || controller.signal.aborted) return;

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

  if (!job) {
    return (
      <div className="space-y-6">
        <StepIndicator current={3} />
        <ErrorBox title="Missing job ID" message="No active run was specified for this plan.">
          <RecoveryActions planId={id} />
        </ErrorBox>
      </div>
    );
  }

  if (fatalError && !data) {
    return (
      <div className="space-y-6">
        <StepIndicator current={3} />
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
      <div className="space-y-6">
        <StepIndicator current={3} />
        <div className={`${cardCls} p-6`}>
          <Loading label="Connecting to pipeline..." />
          {transientError && <p className="text-xs text-amber-700 dark:text-amber-400">{transientError}</p>}
        </div>
      </div>
    );
  }

  const stageIdx = STAGES.findIndex((s) => s.status === data.status);
  const activeStage = STAGES[stageIdx];
  const isFailed = data.status === "failed";
  const progressValue = Math.max(0, Math.min(100, data.progress));

  return (
    <div className="space-y-6">
      <StepIndicator current={3} />

      <div className="space-y-1.5">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-50">
          {isFailed ? "Run stopped" : "Building your watch plan"}
        </h1>
        <p className="text-sm text-slate-600 dark:text-slate-400">
          {activeStage ? activeStage.hint : "Processing your study plan across YouTube transcripts."}
        </p>
      </div>

      <div className={`${cardCls} space-y-6 p-5 sm:p-6`}>
        <ol className="grid grid-cols-2 gap-2.5 sm:grid-cols-5" aria-label="Pipeline stages">
          {STAGES.map((stage, idx) => {
            const isCurrent = stage.status === data.status;
            const isDone = data.status === "done" || (stageIdx >= 0 && idx < stageIdx);
            return (
              <li
                key={stage.status}
                aria-current={isCurrent ? "step" : undefined}
                className={`flex items-center gap-2 rounded-xl border px-3 py-2.5 text-xs font-semibold transition-colors ${
                  isCurrent
                    ? "border-indigo-600 bg-indigo-50 text-indigo-700 dark:border-indigo-500 dark:bg-indigo-950/60 dark:text-indigo-300"
                    : isDone
                      ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300"
                      : "border-slate-200 bg-slate-50/70 text-slate-500 dark:border-slate-800 dark:bg-slate-950/40 dark:text-slate-400"
                }`}
              >
                <span
                  aria-hidden="true"
                  className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[11px] ${
                    isCurrent
                      ? "bg-indigo-600 text-white"
                      : isDone
                        ? "bg-emerald-600 text-white"
                        : "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                  }`}
                >
                  {isDone ? "✓" : idx + 1}
                </span>
                <span className="truncate">{stage.label}</span>
              </li>
            );
          })}
        </ol>

        <div className="space-y-2">
          <div className="flex items-center justify-between gap-3 text-sm">
            <span aria-live="polite" className="font-medium text-slate-800 dark:text-slate-200">
              {data.message || (activeStage ? activeStage.hint : "Working...")}
            </span>
            <span className="font-semibold tabular-nums text-indigo-600 dark:text-indigo-400">
              {progressValue}%
            </span>
          </div>
          <div
            role="progressbar"
            aria-valuenow={progressValue}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Job progress"
            className="h-3 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"
          >
            <div
              className={`h-full rounded-full transition-all duration-500 ease-out ${
                isFailed ? "bg-rose-500" : "bg-indigo-600"
              }`}
              style={{ width: `${progressValue}%` }}
            />
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 dark:border-slate-800">
          <div className="rounded-lg bg-slate-50 px-3.5 py-2.5 dark:bg-slate-950/50">
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
              YouTube Quota
            </p>
            <p className="mt-0.5 text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-100">
              {data.quota_units.toLocaleString()} units
            </p>
          </div>
          <div className="rounded-lg bg-slate-50 px-3.5 py-2.5 dark:bg-slate-950/50">
            <p className="text-[11px] font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
              LLM Tokens
            </p>
            <p className="mt-0.5 text-sm font-semibold tabular-nums text-slate-900 dark:text-slate-100">
              {data.llm_tokens.toLocaleString()}
            </p>
          </div>
        </div>
      </div>

      {transientError && (
        <div
          role="status"
          className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs font-medium text-amber-900 dark:border-amber-900/70 dark:bg-amber-950/40 dark:text-amber-200"
        >
          {transientError}
        </div>
      )}

      {fatalError && (
        <ErrorBox title="Polling stopped" message={fatalError}>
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
    <Suspense fallback={<Loading label="Loading progress view..." />}>
      <RunProgress />
    </Suspense>
  );
}
