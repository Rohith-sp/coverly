"use client";

import { useEffect, useId, useMemo, useState } from "react";
import {
  ApiError,
  deleteSchedule,
  getSchedule,
  putSchedule,
  type PaceMode,
  type ScheduleDay,
  type ScheduleOut,
  type SchedulePace,
} from "@/lib/api";
import { fmtClock, fmtMinutes, isSafeYouTubeUrl } from "@/lib/format";
import { WEEKDAYS, fmtDay, isoDay, mondayOf } from "@/lib/study";
import { ErrorBox } from "@/components/ErrorBox";
import { btn2Cls, btnCls, btnGhostCls, cardCls, eyebrowCls, inputCls } from "@/components/ui";

const WEEKS_SHOWN = 6;
const segCls =
  "flex cursor-pointer items-center justify-center rounded-lg border border-line-strong bg-surface px-3 py-2 text-sm font-medium text-ink-2 transition-colors hover:bg-surface-2 has-[:checked]:border-accent has-[:checked]:bg-accent-soft has-[:checked]:text-ink has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-accent";

function defaultTarget(): string {
  const d = new Date();
  d.setDate(d.getDate() + 28);
  return isoDay(d);
}

function PaceForm({
  initial,
  busy,
  onSubmit,
  onClear,
}: {
  initial: SchedulePace | null;
  busy: boolean;
  onSubmit: (pace: SchedulePace) => void;
  onClear: (() => void) | null;
}) {
  const uid = useId();
  const [mode, setMode] = useState<PaceMode>(initial?.mode ?? "hours");
  const [target, setTarget] = useState(initial?.target_date ?? defaultTarget());
  const [hours, setHours] = useState(String(initial?.hours_per_week ?? 5));
  const [days, setDays] = useState<number[]>(initial?.study_days ?? [0, 1, 2, 3, 4]);
  const [session, setSession] = useState(String(initial?.session_minutes ?? 45));

  const hoursNum = Number(hours);
  const sessionNum = Number(session);
  const minHours = (days.length * 20) / 60;
  const hoursErr =
    mode === "hours" && (!Number.isFinite(hoursNum) || hoursNum <= 0 || hoursNum > 80)
      ? "Enter hours between 0 and 80."
      : mode === "hours" && hoursNum < minHours
        ? `Allow at least 20 minutes per study day (${Math.ceil(minHours * 10) / 10} h a week).`
        : null;
  const sessionErr =
    !Number.isInteger(sessionNum) || sessionNum < 20 || sessionNum > 240
      ? "Session length must be 20 to 240 minutes."
      : null;
  const daysErr = days.length === 0 ? "Pick at least one study day." : null;
  const targetErr = mode === "date" && !/^\d{4}-\d{2}-\d{2}$/.test(target) ? "Pick a date." : null;
  const invalid = Boolean(hoursErr || sessionErr || daysErr || targetErr);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (invalid) return;
    onSubmit({
      mode,
      target_date: mode === "date" ? target : null,
      hours_per_week: mode === "hours" ? hoursNum : null,
      study_days: [...days].sort((a, b) => a - b),
      session_minutes: sessionNum,
    });
  }

  return (
    <form onSubmit={submit} className="space-y-4" noValidate>
      <fieldset>
        <legend className="mb-2 text-sm font-semibold text-ink">Pace by</legend>
        <div className="grid max-w-sm grid-cols-2 gap-2">
          {(
            [
              ["hours", "Hours per week"],
              ["date", "Finish date"],
            ] as const
          ).map(([v, label]) => (
            <label key={v} className={segCls}>
              <input
                type="radio"
                name={`${uid}-mode`}
                value={v}
                checked={mode === v}
                onChange={() => setMode(v)}
                className="sr-only"
              />
              {label}
            </label>
          ))}
        </div>
      </fieldset>

      <div className="flex flex-wrap gap-4">
        {mode === "hours" ? (
          <div>
            <label htmlFor={`${uid}-hours`} className="mb-1.5 block text-sm font-semibold text-ink">
              Hours per week
            </label>
            <input
              id={`${uid}-hours`}
              type="number"
              inputMode="decimal"
              min={0.5}
              max={80}
              step={0.5}
              value={hours}
              aria-invalid={Boolean(hoursErr)}
              aria-describedby={hoursErr ? `${uid}-hours-err` : undefined}
              onChange={(e) => setHours(e.target.value)}
              className={`${inputCls} w-32`}
            />
            {hoursErr && (
              <p id={`${uid}-hours-err`} className="mt-1 text-xs text-bad">
                {hoursErr}
              </p>
            )}
          </div>
        ) : (
          <div>
            <label htmlFor={`${uid}-date`} className="mb-1.5 block text-sm font-semibold text-ink">
              Finish by
            </label>
            <input
              id={`${uid}-date`}
              type="date"
              value={target}
              min={isoDay(new Date())}
              aria-invalid={Boolean(targetErr)}
              onChange={(e) => setTarget(e.target.value)}
              className={`${inputCls} w-44`}
            />
          </div>
        )}
        <div>
          <label htmlFor={`${uid}-session`} className="mb-1.5 block text-sm font-semibold text-ink">
            Session length <span className="font-normal text-ink-3">(min)</span>
          </label>
          <input
            id={`${uid}-session`}
            type="number"
            inputMode="numeric"
            min={20}
            max={240}
            step={5}
            value={session}
            aria-invalid={Boolean(sessionErr)}
            aria-describedby={sessionErr ? `${uid}-session-err` : undefined}
            onChange={(e) => setSession(e.target.value)}
            className={`${inputCls} w-28`}
          />
          {sessionErr && (
            <p id={`${uid}-session-err`} className="mt-1 text-xs text-bad">
              {sessionErr}
            </p>
          )}
        </div>
      </div>

      <fieldset aria-describedby={daysErr ? `${uid}-days-err` : undefined}>
        <legend className="mb-2 text-sm font-semibold text-ink">Study days</legend>
        <div className="grid grid-cols-7 gap-1.5 sm:max-w-md">
          {WEEKDAYS.map((label, d) => (
            <label key={label} className={`${segCls} px-1`}>
              <input
                type="checkbox"
                checked={days.includes(d)}
                onChange={(e) =>
                  setDays((cur) => (e.target.checked ? [...cur, d] : cur.filter((x) => x !== d)))
                }
                className="sr-only"
              />
              {label}
            </label>
          ))}
        </div>
        {daysErr && (
          <p id={`${uid}-days-err`} className="mt-1 text-xs text-bad">
            {daysErr}
          </p>
        )}
      </fieldset>

      <div className="flex flex-wrap gap-2">
        <button type="submit" disabled={busy || invalid} className={btnCls}>
          {busy ? "Saving..." : initial ? "Update schedule" : "Build schedule"}
        </button>
        {onClear && (
          <button type="button" disabled={busy} onClick={onClear} className={btnGhostCls}>
            Remove schedule
          </button>
        )}
      </div>
    </form>
  );
}

function Timeline({ schedule }: { schedule: ScheduleOut }) {
  const [showAll, setShowAll] = useState(false);
  const weeks = useMemo(() => {
    const out: { start: string; days: ScheduleDay[] }[] = [];
    for (const d of schedule.days) {
      const start = mondayOf(d.date);
      if (!out.length || out[out.length - 1].start !== start) out.push({ start, days: [] });
      out[out.length - 1].days.push(d);
    }
    return out;
  }, [schedule.days]);
  const shown = showAll ? weeks : weeks.slice(0, WEEKS_SHOWN);
  const todayHasWork = schedule.days.some((d) => d.date === schedule.today);

  return (
    <div className="space-y-5">
      {!todayHasWork && (
        <p className="rounded-xl border border-line bg-surface-2/60 px-4 py-2.5 text-sm text-ink-2">
          Nothing scheduled for today ({fmtDay(schedule.today)}).
        </p>
      )}
      {shown.map((w) => (
        <section key={w.start} aria-label={`Week of ${fmtDay(w.start, { weekday: undefined })}`}>
          <h3 className={`${eyebrowCls} mb-2`}>
            Week of {fmtDay(w.start, { weekday: undefined })} ·{" "}
            {fmtMinutes(w.days.reduce((s, d) => s + d.minutes, 0))}
          </h3>
          <ol className="space-y-2">
            {w.days.map((d) => {
              const isToday = d.date === schedule.today;
              return (
                <li
                  key={d.date}
                  aria-current={isToday ? "date" : undefined}
                  className={`rounded-xl border p-3 sm:p-4 ${
                    isToday ? "border-accent bg-accent-soft/60" : "border-line bg-surface"
                  }`}
                >
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-semibold text-ink">
                      {fmtDay(d.date)}
                      {isToday && (
                        <span className="ml-2 rounded-full bg-accent px-2 py-0.5 text-[11px] font-semibold text-accent-ink">
                          Today
                        </span>
                      )}
                    </p>
                    <p className="text-xs tabular-nums text-ink-3">{fmtMinutes(d.minutes)}</p>
                  </div>
                  <ul className="space-y-1.5">
                    {d.parts.map((p) => (
                      <li
                        key={`${p.item_key}-${p.part}`}
                        className="flex flex-wrap items-baseline gap-x-2 gap-y-1 text-sm"
                      >
                        <span className="w-7 shrink-0 text-xs font-bold tabular-nums text-ink-3">
                          #{p.item_index + 1}
                        </span>
                        {isSafeYouTubeUrl(p.url) ? (
                          <a
                            href={p.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="min-w-0 flex-1 truncate font-medium text-ink hover:text-accent hover:underline"
                          >
                            {p.title}
                            <span className="sr-only"> (opens YouTube in a new tab)</span>
                          </a>
                        ) : (
                          <span className="min-w-0 flex-1 truncate font-medium text-ink">{p.title}</span>
                        )}
                        <span className="text-xs tabular-nums text-ink-3">
                          {fmtClock(p.start_s)} to {fmtClock(p.end_s)}
                          {p.parts > 1 && ` · part ${p.part} of ${p.parts}`} · {fmtMinutes(p.minutes)}
                        </span>
                        {p.overdue && (
                          <span className="rounded-full border border-warn-line bg-warn-soft px-2 py-0.5 text-[11px] font-semibold text-warn">
                            Overdue
                          </span>
                        )}
                      </li>
                    ))}
                  </ul>
                </li>
              );
            })}
          </ol>
        </section>
      ))}
      {weeks.length > WEEKS_SHOWN && (
        <button type="button" onClick={() => setShowAll((v) => !v)} className={btn2Cls}>
          {showAll ? "Show fewer weeks" : `Show all ${weeks.length} weeks`}
        </button>
      )}
    </div>
  );
}

export function SchedulePanel({ planId, version }: { planId: string; version: number }) {
  const [schedule, setSchedule] = useState<ScheduleOut | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    const ctrl = new AbortController();
    getSchedule(planId, ctrl.signal)
      .then((s) => {
        setSchedule(s);
        setLoadError(null);
      })
      .catch((err: unknown) => {
        if (ctrl.signal.aborted) return;
        setLoadError(err instanceof ApiError ? err.message : "Could not load the schedule.");
      });
    return () => ctrl.abort();
  }, [planId, version]);

  async function save(pace: SchedulePace) {
    setBusy(true);
    setSaveError(null);
    try {
      setSchedule(await putSchedule(planId, pace));
      setEditing(false);
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : "Could not save the schedule.");
    } finally {
      setBusy(false);
    }
  }

  async function clear() {
    setBusy(true);
    setSaveError(null);
    try {
      await deleteSchedule(planId);
      setSchedule(await getSchedule(planId));
      setEditing(false);
    } catch (err) {
      setSaveError(err instanceof ApiError ? err.message : "Could not remove the schedule.");
    } finally {
      setBusy(false);
    }
  }

  const pace = schedule?.pace ?? null;
  const showForm = schedule !== null && (pace === null || editing);

  return (
    <section aria-labelledby="schedule-heading" aria-busy={schedule === null} className={`${cardCls} space-y-5 p-5 sm:p-6`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h2 id="schedule-heading" className="font-display text-xl font-semibold text-ink">
            Schedule
          </h2>
          <p className="text-sm text-ink-2">
            Spreads the remaining items over your study days, in syllabus order, using realistic
            time.
          </p>
        </div>
        {pace && !editing && (
          <button type="button" onClick={() => setEditing(true)} className={btn2Cls}>
            Change pace
          </button>
        )}
      </div>

      {loadError && <ErrorBox title="Could not load the schedule" message={loadError} />}
      {schedule === null && !loadError && (
        <div role="status" className="space-y-2">
          <span className="sr-only">Loading schedule</span>
          <div className="skeleton h-5 w-56" />
          <div className="skeleton h-16 rounded-xl" />
        </div>
      )}

      {showForm && (
        <PaceForm
          key={JSON.stringify(pace)}
          initial={pace}
          busy={busy}
          onSubmit={(p) => void save(p)}
          onClear={pace ? () => void clear() : null}
        />
      )}
      {saveError && <ErrorBox title="Schedule not saved" message={saveError} />}

      {schedule && pace && !editing && (
        <div className="space-y-5">
          <dl className="grid gap-3 text-sm sm:grid-cols-3">
            <div className="rounded-xl bg-surface-2/60 p-3">
              <dt className={eyebrowCls}>Pace</dt>
              <dd className="mt-1 font-medium text-ink">
                {pace.mode === "hours"
                  ? `${pace.hours_per_week} h / week`
                  : `Finish by ${fmtDay(pace.target_date ?? schedule.today)}`}
                <span className="block text-xs font-normal text-ink-3">
                  {pace.study_days.map((d) => WEEKDAYS[d]).join(", ")} · {pace.session_minutes} min
                  sessions
                </span>
              </dd>
            </div>
            <div className="rounded-xl bg-surface-2/60 p-3">
              <dt className={eyebrowCls}>Per study day</dt>
              <dd className="mt-1 font-medium text-ink">
                {schedule.daily_minutes ? `Up to ${fmtMinutes(schedule.daily_minutes)}` : "Nothing left"}
                <span className="block text-xs font-normal text-ink-3">
                  {fmtMinutes(schedule.weekly_minutes)} a week
                </span>
              </dd>
            </div>
            <div className="rounded-xl bg-surface-2/60 p-3">
              <dt className={eyebrowCls}>Finish</dt>
              <dd className="mt-1 font-medium text-ink">
                {schedule.finish_date ? fmtDay(schedule.finish_date, { year: "numeric" }) : "All done"}
                {schedule.overdue_count > 0 && (
                  <span className="block text-xs font-medium text-warn">
                    {schedule.overdue_count} item{schedule.overdue_count === 1 ? "" : "s"} behind
                    pace
                  </span>
                )}
              </dd>
            </div>
          </dl>
          {schedule.warning && (
            <ErrorBox tone="warn" title="Target date does not fit" message={schedule.warning} />
          )}
          {schedule.days.length > 0 ? (
            <Timeline schedule={schedule} />
          ) : (
            <p className="text-sm text-ink-2">Nothing left to schedule. Every item is done or skipped.</p>
          )}
        </div>
      )}
    </section>
  );
}
