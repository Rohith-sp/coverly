"use client";

import { useId, useMemo, useRef, useState } from "react";
import {
  ApiError,
  itemKey,
  putProgress,
  type ItemProgress,
  type ProgressUpdate,
  type ResultItem,
} from "@/lib/api";
import { fmtMinutes } from "@/lib/format";
import { pct, resumeLink, summarize, type ProgressMap } from "@/lib/study";
import { Meter } from "@/components/Meter";
import { ResultCard } from "@/components/ResultCard";
import { SchedulePanel } from "@/components/SchedulePanel";
import { btn2Cls, btnCls, btnGhostCls, cardCls, eyebrowCls, inputCls } from "@/components/ui";

const smallBtn =
  "inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent disabled:opacity-50";

function ItemControls({
  item,
  progress,
  error,
  onUpdate,
}: {
  item: ResultItem;
  progress: ItemProgress | undefined;
  error: string | undefined;
  onUpdate: (body: ProgressUpdate) => void;
}) {
  const uid = useId();
  const status = progress?.status ?? "todo";
  const [minutes, setMinutes] = useState("");
  const [note, setNote] = useState(progress?.note ?? "");
  const defaultMin = Math.max(1, Math.round((item.end_s - item.start_s) / 60));
  const minNum = Number(minutes);
  const minBad = minutes.trim() !== "" && (!Number.isInteger(minNum) || minNum < 1 || minNum > 1440);

  function onSave(e: React.FormEvent) {
    e.preventDefault();
    if (minBad) return;
    const body: ProgressUpdate = { status, note: note.trim() };
    if (minutes.trim() !== "") {
      body.status = "done";
      body.minutes_spent = minNum;
    }
    onUpdate(body);
    setMinutes("");
  }

  return (
    <div className="space-y-2 border-t border-line pt-3">
      <div className="flex flex-wrap items-center gap-2">
        {status === "todo" ? (
          <>
            <button
              type="button"
              onClick={() => onUpdate({ status: "done" })}
              className={`${smallBtn} bg-ok-soft text-ok ring-1 ring-ok-line hover:bg-ok hover:text-bg`}
              aria-label={`Mark "${item.title}" done`}
            >
              <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="h-3.5 w-3.5">
                <path
                  fillRule="evenodd"
                  d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.58l7.3-7.3a1 1 0 0 1 1.4 0Z"
                  clipRule="evenodd"
                />
              </svg>
              Done
            </button>
            <button
              type="button"
              onClick={() => onUpdate({ status: "skipped" })}
              className={`${smallBtn} text-ink-2 ring-1 ring-line-strong hover:bg-surface-2`}
              aria-label={`Skip "${item.title}"`}
            >
              Skip
            </button>
          </>
        ) : (
          <button
            type="button"
            onClick={() => onUpdate({ status: "todo" })}
            className={`${smallBtn} text-ink-2 ring-1 ring-line-strong hover:bg-surface-2`}
            aria-label={`Undo ${status} for "${item.title}"`}
          >
            Undo
          </button>
        )}
        {status === "done" && progress?.minutes_spent != null && (
          <span className="text-xs text-ink-3">{fmtMinutes(progress.minutes_spent)} logged</span>
        )}
        {status === "todo" && progress?.position_s ? (
          <span className="text-xs text-ink-3">Partly watched</span>
        ) : null}
      </div>
      {progress?.note && <p className="text-xs text-ink-2">Note: {progress.note}</p>}
      <details className="group/d text-sm">
        <summary className="cursor-pointer select-none text-xs font-medium text-ink-3 hover:text-ink">
          Log time or add a resume note
        </summary>
        <form onSubmit={onSave} className="mt-2 flex flex-wrap items-end gap-2">
          <div>
            <label htmlFor={`${uid}-min`} className="mb-1 block text-xs font-medium text-ink-2">
              Minutes spent
            </label>
            <input
              id={`${uid}-min`}
              type="number"
              inputMode="numeric"
              min={1}
              max={1440}
              value={minutes}
              placeholder={String(defaultMin)}
              aria-invalid={minBad}
              aria-describedby={`${uid}-min-hint`}
              onChange={(e) => setMinutes(e.target.value)}
              className={`${inputCls} w-24 py-1.5`}
            />
          </div>
          <div className="min-w-[12rem] flex-1">
            <label htmlFor={`${uid}-note`} className="mb-1 block text-xs font-medium text-ink-2">
              Resume note
            </label>
            <input
              id={`${uid}-note`}
              type="text"
              maxLength={280}
              value={note}
              placeholder="e.g. stopped at the cache example"
              onChange={(e) => setNote(e.target.value)}
              className={`${inputCls} py-1.5`}
            />
          </div>
          <button type="submit" disabled={minBad} className={`${btn2Cls} py-1.5`}>
            Save
          </button>
          <p id={`${uid}-min-hint`} className={`w-full text-xs ${minBad ? "text-bad" : "text-ink-3"}`}>
            {minBad
              ? "Enter whole minutes between 1 and 1,440."
              : "Entering minutes marks the item done and tunes your realistic time estimate."}
          </p>
        </form>
      </details>
      {error && (
        <p role="alert" className="text-xs font-medium text-bad">
          {error}
        </p>
      )}
    </div>
  );
}

export function StudyResult({
  planId,
  items,
  initialProgress,
  initialRatio,
}: {
  planId: string;
  items: ResultItem[];
  initialProgress: ItemProgress[];
  initialRatio: number;
}) {
  const [progress, setProgress] = useState<ProgressMap>(() =>
    Object.fromEntries(initialProgress.map((p) => [p.item_key, p])),
  );
  const [ratio, setRatio] = useState(initialRatio);
  const [version, setVersion] = useState(0);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [announce, setAnnounce] = useState("");
  const seqs = useRef(new Map<string, number>());

  const summary = useMemo(() => summarize(items, progress, ratio), [items, progress, ratio]);
  const handled = summary.items_done + summary.items_skipped;
  const nextIdx = items.findIndex((i) => (progress[itemKey(i)]?.status ?? "todo") === "todo");
  const next = nextIdx >= 0 ? items[nextIdx] : null;
  const nextLink = next ? resumeLink(next, progress[itemKey(next)]) : null;

  async function update(item: ResultItem, body: ProgressUpdate) {
    const key = itemKey(item);
    const prev = progress[key];
    const optimistic: ItemProgress = {
      item_key: key,
      status: body.status,
      minutes_spent: body.status === "done" ? (body.minutes_spent ?? prev?.minutes_spent ?? null) : null,
      note: body.note == null ? (prev?.note ?? null) : body.note || null,
      position_s: body.status === "todo" ? (body.position_s ?? prev?.position_s ?? null) : null,
      done_at: body.status === "done" ? new Date().toISOString() : null,
    };
    setProgress((m) => ({ ...m, [key]: optimistic }));
    setErrors((e) => {
      if (!(key in e)) return e;
      const n = { ...e };
      delete n[key];
      return n;
    });
    const seq = (seqs.current.get(key) ?? 0) + 1;
    seqs.current.set(key, seq);
    try {
      const saved = await putProgress(planId, key, body);
      if (seqs.current.get(key) !== seq) return;
      setProgress((m) => ({ ...m, [key]: saved.progress }));
      setRatio(saved.calibration.ratio);
      setVersion((v) => v + 1);
      setAnnounce(
        `${item.title}: ${saved.progress.status === "todo" ? "back to do" : saved.progress.status}.`,
      );
    } catch (err) {
      if (seqs.current.get(key) !== seq) return;
      setProgress((m) => {
        const n = { ...m };
        if (prev) n[key] = prev;
        else delete n[key];
        return n;
      });
      const msg = err instanceof ApiError ? err.message : "Could not save. Try again.";
      setErrors((e) => ({ ...e, [key]: msg }));
    }
  }

  return (
    <div className="space-y-8">
      <p className="sr-only" role="status" aria-live="polite">
        {announce}
      </p>
      <section aria-labelledby="progress-heading" className={`${cardCls} space-y-5 p-5 sm:p-6`}>
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <h2 id="progress-heading" className="font-display text-xl font-semibold text-ink">
              Your progress
            </h2>
            <p className="text-sm text-ink-2">
              {handled === summary.items_total
                ? "Every item is done or skipped."
                : `${fmtMinutes(summary.realistic_remaining_minutes)} of realistic study time left.`}
            </p>
          </div>
          {next && nextLink ? (
            <a href={nextLink} target="_blank" rel="noopener noreferrer" className={btnCls}>
              Continue where you left off
              <span className="sr-only">
                {" "}
                (item {nextIdx + 1}, {next.title}, opens YouTube in a new tab)
              </span>
            </a>
          ) : next ? (
            <a href={`#item-${nextIdx + 1}`} className={btnCls}>
              Go to item {nextIdx + 1}
            </a>
          ) : null}
        </div>
        <div className="grid gap-5 sm:grid-cols-2">
          <div className="space-y-2">
            <div className="flex items-baseline justify-between gap-2">
              <p className={eyebrowCls}>Items</p>
              <p className="text-sm tabular-nums text-ink-2">
                {handled} / {summary.items_total} · {pct(handled, summary.items_total)}%
              </p>
            </div>
            <Meter value={handled} max={summary.items_total} label="Items done or skipped" tone="ok" />
            <p className="text-xs text-ink-3">
              {summary.items_done} done, {summary.items_skipped} skipped
            </p>
          </div>
          <div className="space-y-2">
            <div className="flex items-baseline justify-between gap-2">
              <p className={eyebrowCls}>Video minutes</p>
              <p className="text-sm tabular-nums text-ink-2">
                {fmtMinutes(summary.planned_minutes - summary.remaining_minutes)} /{" "}
                {fmtMinutes(summary.planned_minutes)}
              </p>
            </div>
            <Meter
              value={summary.planned_minutes - summary.remaining_minutes}
              max={summary.planned_minutes}
              label="Video minutes completed"
            />
            <p className="text-xs text-ink-3">
              Planned {fmtMinutes(summary.planned_minutes)} of video, realistic{" "}
              {fmtMinutes(summary.realistic_total_minutes)} at your pace (×{ratio.toFixed(2)}).
              Remaining: {fmtMinutes(summary.remaining_minutes)} video,{" "}
              {fmtMinutes(summary.realistic_remaining_minutes)} realistic.
            </p>
          </div>
        </div>
      </section>

      <SchedulePanel planId={planId} version={version} />

      <section aria-label="Watch plan">
        <ol className="space-y-3.5">
          {items.map((item, idx) => {
            const key = itemKey(item);
            const p = progress[key];
            return (
              <ResultCard
                key={`${key}-${idx}`}
                item={item}
                index={idx}
                status={p?.status ?? "todo"}
                controls={
                  <ItemControls
                    key={p?.note ?? ""}
                    item={item}
                    progress={p}
                    error={errors[key]}
                    onUpdate={(body) => void update(item, body)}
                  />
                }
              />
            );
          })}
        </ol>
        {next && (
          <p className="mt-4 text-right">
            <a href={`#item-${nextIdx + 1}`} className={btnGhostCls}>
              Jump to next to-do (item {nextIdx + 1})
            </a>
          </p>
        )}
      </section>
    </div>
  );
}
