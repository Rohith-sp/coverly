"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  ApiError,
  getToday,
  putProgress,
  type ProgressUpdate,
  type TodayEntry,
  type TodayOut,
} from "@/lib/api";
import { fmtClock, fmtMinutes, isSafeYouTubeUrl } from "@/lib/format";
import { fmtDay, pct } from "@/lib/study";
import { ErrorBox } from "@/components/ErrorBox";
import { Meter } from "@/components/Meter";
import { btn2Cls, btnCls, cardCls, eyebrowCls } from "@/components/ui";

type EntryState = "todo" | "done" | "skipped" | "part";

const smallBtn =
  "inline-flex items-center justify-center rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-50";

const entryId = (e: TodayEntry) => `${e.plan_id}:${e.part.item_key}:${e.part.part}`;

/** Done on a non-final part records the resume point and the part's minutes; the item stays to do. */
function doneBody(e: TodayEntry): ProgressUpdate {
  const p = e.part;
  if (p.part < p.parts) {
    return { status: "todo", position_s: p.end_s - p.range_start_s, minutes_spent: p.minutes };
  }
  return { status: "done" };
}

export function TodayView() {
  const [data, setData] = useState<TodayOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [entries, setEntries] = useState<TodayEntry[]>([]);
  const [states, setStates] = useState<Record<string, EntryState>>({});
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({});
  const [announce, setAnnounce] = useState("");
  const loadSeq = useRef(0);

  const load = useCallback(async (signal?: AbortSignal) => {
    const seq = ++loadSeq.current;
    try {
      const out = await getToday(signal);
      if (seq !== loadSeq.current) return;
      setData(out);
      setError(null);
      // Keep entries already acted on today visible so they can be undone.
      setEntries((prev) => {
        const fresh = new Set(out.entries.map(entryId));
        const kept = prev.filter((e) => !fresh.has(entryId(e)));
        return [...out.entries, ...kept];
      });
    } catch (err) {
      if (signal?.aborted || seq !== loadSeq.current) return;
      setError(err instanceof ApiError ? err.message : "Could not load today's sessions.");
    }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    void load(ctrl.signal);
    return () => ctrl.abort();
  }, [load]);

  async function act(e: TodayEntry, next: EntryState, body: ProgressUpdate) {
    const id = entryId(e);
    const prev = states[id] ?? "todo";
    setStates((s) => ({ ...s, [id]: next }));
    setRowErrors((r) => {
      const n = { ...r };
      delete n[id];
      return n;
    });
    try {
      await putProgress(e.plan_id, e.part.item_key, body);
      setAnnounce(`${e.part.title}: ${next === "todo" ? "back to do" : next === "part" ? "part done" : next}.`);
      await load();
    } catch (err) {
      setStates((s) => ({ ...s, [id]: prev }));
      setRowErrors((r) => ({
        ...r,
        [id]: err instanceof ApiError ? err.message : "Could not save. Try again.",
      }));
    }
  }

  if (error && !data) {
    return (
      <ErrorBox title="Could not load today" message={error}>
        <button type="button" onClick={() => void load()} className={btn2Cls}>
          Try again
        </button>
      </ErrorBox>
    );
  }
  if (!data) {
    return (
      <div role="status" className="space-y-3">
        <span className="sr-only">Loading today&apos;s sessions</span>
        <div className="skeleton h-24 rounded-2xl" />
        <div className="skeleton h-20 rounded-2xl" />
        <div className="skeleton h-20 rounded-2xl" />
      </div>
    );
  }

  const { week } = data;
  const todayMinutes = data.entries.reduce((s, e) => s + e.part.minutes, 0);

  return (
    <div className="space-y-6">
      <p className="sr-only" role="status" aria-live="polite">
        {announce}
      </p>
      <section aria-labelledby="week-heading" className={`${cardCls} space-y-3 p-5 sm:p-6`}>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 id="week-heading" className={eyebrowCls}>
            This week (from {fmtDay(week.week_start, { weekday: undefined })})
          </h2>
          <p className="text-sm tabular-nums text-ink-2">
            {fmtMinutes(week.done_minutes)}
            {week.target_minutes > 0 && ` of ${fmtMinutes(week.target_minutes)} target`}
          </p>
        </div>
        {week.target_minutes > 0 ? (
          <Meter
            value={week.done_minutes}
            max={week.target_minutes}
            label="Minutes studied this week against target"
            tone={week.done_minutes >= week.target_minutes ? "ok" : "accent"}
          />
        ) : (
          <p className="text-sm text-ink-3">Set a pace on a plan to get a weekly target.</p>
        )}
        {week.target_minutes > 0 && (
          <p className="text-xs text-ink-3">{pct(week.done_minutes, week.target_minutes)}% of this week&apos;s target</p>
        )}
      </section>

      {error && <ErrorBox tone="warn" title="Could not refresh" message={error} />}

      {entries.length === 0 ? (
        <section className={`${cardCls} space-y-3 p-8 text-center`}>
          <h2 className="font-display text-xl font-semibold text-ink">Nothing scheduled today</h2>
          <p className="mx-auto max-w-md text-sm text-ink-2">
            Either today is not a study day, today&apos;s work is done, or no plan has a schedule
            yet. Open a plan&apos;s results and set a pace in the Schedule panel.
          </p>
          <Link href="/plans" className={btnCls}>
            Open my plans
          </Link>
        </section>
      ) : (
        <section aria-labelledby="sessions-heading" className="space-y-3">
          <div className="flex items-baseline justify-between gap-2">
            <h2 id="sessions-heading" className="font-display text-xl font-semibold text-ink">
              {fmtDay(data.date)}
            </h2>
            <p className="text-sm tabular-nums text-ink-3">{fmtMinutes(todayMinutes)} left today</p>
          </div>
          <ul className="space-y-3">
            {entries.map((e) => {
              const id = entryId(e);
              const st = states[id] ?? "todo";
              const p = e.part;
              const finished = st !== "todo";
              return (
                <li
                  key={id}
                  className={`${cardCls} space-y-3 p-4 sm:p-5 ${finished ? "opacity-70" : ""}`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0 space-y-1">
                      <Link
                        href={`/plans/${encodeURIComponent(e.plan_id)}#item-${p.item_index + 1}`}
                        className="text-xs font-semibold text-accent hover:underline"
                      >
                        {e.plan_title} · item {p.item_index + 1}
                      </Link>
                      {isSafeYouTubeUrl(p.url) ? (
                        <a
                          href={p.url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="block font-semibold leading-snug text-ink hover:text-accent"
                        >
                          {p.title}
                          <span className="sr-only"> (opens YouTube in a new tab)</span>
                        </a>
                      ) : (
                        <p className="font-semibold leading-snug text-ink">{p.title}</p>
                      )}
                      <p className="text-xs tabular-nums text-ink-3">
                        {p.channel} · {fmtClock(p.start_s)} to {fmtClock(p.end_s)}
                        {p.parts > 1 && ` · part ${p.part} of ${p.parts}`} · about{" "}
                        {fmtMinutes(p.minutes)}
                      </p>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {p.overdue && (
                        <span className="rounded-full border border-warn-line bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn">
                          Overdue
                        </span>
                      )}
                      {finished && (
                        <span className="rounded-full border border-ok-line bg-ok-soft px-2 py-0.5 text-[11px] font-semibold text-ok">
                          {st === "skipped" ? "Skipped" : st === "part" ? "Part done" : "Done"}
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {!finished ? (
                      <>
                        <button
                          type="button"
                          onClick={() => void act(e, p.part < p.parts ? "part" : "done", doneBody(e))}
                          className={`${smallBtn} bg-ok-soft text-ok ring-1 ring-ok-line hover:bg-ok hover:text-bg`}
                          aria-label={`Mark "${p.title}"${p.parts > 1 ? ` part ${p.part}` : ""} done`}
                        >
                          {p.part < p.parts ? "Done with this part" : "Done"}
                        </button>
                        <button
                          type="button"
                          onClick={() => void act(e, "skipped", { status: "skipped" })}
                          className={`${smallBtn} text-ink-2 ring-1 ring-line-strong hover:bg-surface-2`}
                          aria-label={`Skip "${p.title}"`}
                        >
                          Skip
                        </button>
                      </>
                    ) : (
                      st !== "part" && (
                        <button
                          type="button"
                          onClick={() => void act(e, "todo", { status: "todo" })}
                          className={`${smallBtn} text-ink-2 ring-1 ring-line-strong hover:bg-surface-2`}
                          aria-label={`Undo for "${p.title}"`}
                        >
                          Undo
                        </button>
                      )
                    )}
                  </div>
                  {rowErrors[id] && (
                    <p role="alert" className="text-xs font-medium text-bad">
                      {rowErrors[id]}
                    </p>
                  )}
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </div>
  );
}
