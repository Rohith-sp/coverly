"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ApiError, MAX_TOPICS, loginHref, runPlan, updateTopics, type PlanOut } from "@/lib/api";
import { ErrorBox } from "@/components/ErrorBox";
import {
  btn2Cls,
  btnCls,
  btnDangerGhostCls,
  btnGhostCls,
  cardCls,
  chipCls,
  h1Cls,
  iconBtnCls,
  inputCls,
} from "@/components/ui";

interface TopicDraft {
  uid: string;
  topic_id: string | null;
  name: string;
}

interface ModuleDraft {
  uid: string;
  name: string;
  topics: TopicDraft[];
}

const LEVEL_LABELS: Record<PlanOut["level"], string> = {
  beginner: "Beginner · depth 1",
  interview: "Interview · depth 2",
  deep: "Deep · depth 3",
};

const LANG_LABELS: Record<PlanOut["language"], string> = {
  en: "English",
  hi: "Hindi",
  both: "English + Hindi",
};

function toDraftModules(plan: PlanOut): ModuleDraft[] {
  return plan.modules.map((m, i) => ({
    uid: `m${i}`,
    name: m.name,
    topics: m.topics.map((t, k) => ({ uid: `t${i}-${k}`, topic_id: t.topic_id, name: t.name })),
  }));
}

function move<T>(list: T[], from: number, to: number): T[] {
  if (to < 0 || to >= list.length) return list;
  const next = list.slice();
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

const Chevron = ({ down }: { down?: boolean }) => (
  <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className={`h-4 w-4 ${down ? "rotate-180" : ""}`}>
    <path fillRule="evenodd" d="M14.77 12.79a.75.75 0 0 1-1.06-.02L10 8.83l-3.71 3.94a.75.75 0 1 1-1.08-1.04l4.25-4.5a.75.75 0 0 1 1.08 0l4.25 4.5a.75.75 0 0 1-.02 1.06Z" clipRule="evenodd" />
  </svg>
);

const Trash = () => (
  <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4">
    <path fillRule="evenodd" d="M8.75 1A2.75 2.75 0 0 0 6 3.75v.44c-.8.1-1.6.22-2.38.36a.75.75 0 1 0 .26 1.48l.15-.02.7 9.9A2.75 2.75 0 0 0 7.48 18h5.04a2.75 2.75 0 0 0 2.75-2.09l.7-9.9.15.02a.75.75 0 1 0 .26-1.48A32 32 0 0 0 14 4.19v-.44A2.75 2.75 0 0 0 11.25 1h-2.5ZM7.5 3.75c0-.69.56-1.25 1.25-1.25h2.5c.69 0 1.25.56 1.25 1.25v.31a32 32 0 0 0-5 0v-.31Z" clipRule="evenodd" />
  </svg>
);

export function ReviewEditor({ plan }: { plan: PlanOut }) {
  const router = useRouter();
  const nextUidRef = useRef(0);
  const pendingFocus = useRef<string | null>(null);
  const nextUid = (prefix: string) => {
    nextUidRef.current += 1;
    return `new-${prefix}${nextUidRef.current}`;
  };

  const [modules, setModules] = useState<ModuleDraft[]>(() => toDraftModules(plan));
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [runningPlanId, setRunningPlanId] = useState<string | null>(null);

  const total = modules.reduce((n, m) => n + m.topics.length, 0);
  const over = total > MAX_TOPICS;
  const pct = Math.min(100, Math.round((total / MAX_TOPICS) * 100));
  const valid =
    !over &&
    total > 0 &&
    modules.every(
      (m) =>
        m.name.trim().length > 0 &&
        m.topics.length > 0 &&
        m.topics.every((t) => t.name.trim().length > 0),
    );

  // Warn before leaving with unsaved edits.
  useEffect(() => {
    if (!dirty || busy) return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [dirty, busy]);

  function mutate(updater: (prev: ModuleDraft[]) => ModuleDraft[]) {
    setModules(updater);
    setDirty(true);
    setError(null);
  }

  function updateModule(uid: string, fn: (m: ModuleDraft) => ModuleDraft) {
    mutate((prev) => prev.map((m) => (m.uid === uid ? fn(m) : m)));
  }

  function addTopic(modUid: string, atIndex?: number) {
    if (total >= MAX_TOPICS) return;
    const uid = nextUid("t");
    pendingFocus.current = uid;
    updateModule(modUid, (m) => {
      const topics = m.topics.slice();
      topics.splice(atIndex ?? topics.length, 0, { uid, topic_id: null, name: "" });
      return { ...m, topics };
    });
  }

  function addModule() {
    if (total >= MAX_TOPICS) return;
    const topicUid = nextUid("t");
    pendingFocus.current = topicUid;
    mutate((prev) => [
      ...prev,
      {
        uid: nextUid("m"),
        name: `Module ${prev.length + 1}`,
        topics: [{ uid: topicUid, topic_id: null, name: "" }],
      },
    ]);
  }

  async function onFind() {
    if (!valid || busy) return;
    setBusy(true);
    setError(null);
    try {
      if (dirty) {
        await updateTopics(plan.plan_id, {
          modules: modules.map((m) => ({
            name: m.name.trim(),
            topics: m.topics.map((t) => ({ topic_id: t.topic_id ?? null, name: t.name.trim() })),
          })),
        });
        setDirty(false);
      }
      const { job_id } = await runPlan(plan.plan_id);
      router.push(`/plans/${plan.plan_id}/run?job=${encodeURIComponent(job_id)}`);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        router.push(loginHref(`/plans/${plan.plan_id}/review`));
        return;
      }
      setRunningPlanId(err instanceof ApiError ? (err.planId ?? null) : null);
      setError(err instanceof Error ? err.message : "Something went wrong.");
      setBusy(false);
    }
  }

  const invalidCls = "border-bad hover:border-bad";

  return (
    <div className="space-y-6">
      <div className="space-y-3">
        <h1 className={h1Cls}>{plan.title}</h1>
        <div className="flex flex-wrap items-center gap-1.5">
          <span className={`${chipCls} border-accent-line bg-accent-soft text-accent`}>
            {LEVEL_LABELS[plan.level]}
          </span>
          <span className={chipCls}>{LANG_LABELS[plan.language]}</span>
          {plan.budget_hours !== null && <span className={chipCls}>{plan.budget_hours}h budget</span>}
        </div>
        <p className="max-w-2xl text-sm leading-relaxed text-ink-2">
          This is what Coverly will search for. Rename, reorder, add or remove topics. Each topic
          is checked against video transcripts, so specific names work best.
        </p>
      </div>

      {modules.length === 0 ? (
        <div className={`${cardCls} space-y-3 p-10 text-center`}>
          <p className="font-display text-lg font-semibold text-ink">No modules left</p>
          <p className="text-sm text-ink-3">Add a module with at least one topic to continue.</p>
          <button type="button" disabled={busy} className={btn2Cls} onClick={addModule}>
            + Add module
          </button>
        </div>
      ) : (
        <ol className="space-y-4">
          {modules.map((mod, modIndex) => {
            const modEmpty = mod.name.trim() === "";
            return (
              <li key={mod.uid} className={`${cardCls} animate-fade overflow-hidden`}>
                <div className="flex items-center gap-2 border-b border-line bg-surface-2/60 px-3 py-2.5 sm:px-4">
                  <span
                    aria-hidden="true"
                    className="flex h-6 min-w-6 items-center justify-center rounded-md bg-ink px-1.5 text-xs font-semibold text-bg"
                  >
                    {modIndex + 1}
                  </span>
                  <input
                    aria-label={`Module ${modIndex + 1} name`}
                    value={mod.name}
                    disabled={busy}
                    maxLength={200}
                    placeholder="Module name"
                    onChange={(e) => updateModule(mod.uid, (c) => ({ ...c, name: e.target.value }))}
                    ref={(el) => {
                      if (el && pendingFocus.current === mod.uid) {
                        el.focus();
                        pendingFocus.current = null;
                      }
                    }}
                    className={`${inputCls} min-w-0 flex-1 border-transparent bg-transparent px-2 py-1.5 font-display text-base font-semibold hover:border-line-strong focus-visible:bg-surface ${modEmpty ? invalidCls : ""}`}
                  />
                  <button
                    type="button"
                    disabled={busy || modIndex === 0}
                    aria-label={`Move module ${modIndex + 1} up`}
                    className={iconBtnCls}
                    onClick={() => mutate((p) => move(p, modIndex, modIndex - 1))}
                  >
                    <Chevron />
                  </button>
                  <button
                    type="button"
                    disabled={busy || modIndex === modules.length - 1}
                    aria-label={`Move module ${modIndex + 1} down`}
                    className={iconBtnCls}
                    onClick={() => mutate((p) => move(p, modIndex, modIndex + 1))}
                  >
                    <Chevron down />
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    aria-label={`Delete module ${mod.name || modIndex + 1}`}
                    className={btnDangerGhostCls}
                    onClick={() => mutate((p) => p.filter((m) => m.uid !== mod.uid))}
                  >
                    <Trash />
                  </button>
                </div>

                <div className="space-y-1 p-3 sm:p-4">
                  {mod.topics.length === 0 && (
                    <p className="rounded-lg border border-dashed border-line-strong px-3 py-2 text-xs text-ink-3">
                      No topics yet. Add one below or delete this module.
                    </p>
                  )}
                  <ul className="space-y-1.5">
                    {mod.topics.map((topic, ti) => {
                      const topicEmpty = topic.name.trim() === "";
                      return (
                        <li key={topic.uid} className="group flex items-center gap-1.5">
                          <span aria-hidden="true" className="w-5 shrink-0 text-right text-xs tabular-nums text-ink-3">
                            {ti + 1}
                          </span>
                          <input
                            aria-label={`Topic ${ti + 1} in module ${modIndex + 1}`}
                            value={topic.name}
                            disabled={busy}
                            maxLength={200}
                            placeholder="Topic name"
                            ref={(el) => {
                              if (el && pendingFocus.current === topic.uid) {
                                el.focus();
                                pendingFocus.current = null;
                              }
                            }}
                            onChange={(e) => {
                              const nextName = e.target.value;
                              updateModule(mod.uid, (c) => ({
                                ...c,
                                topics: c.topics.map((t) =>
                                  t.uid === topic.uid
                                    ? { ...t, name: nextName, topic_id: nextName !== t.name ? null : t.topic_id }
                                    : t,
                                ),
                              }));
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                e.preventDefault();
                                addTopic(mod.uid, ti + 1);
                              } else if (e.key === "Backspace" && topic.name === "" && mod.topics.length > 1) {
                                e.preventDefault();
                                const prev = mod.topics[ti - 1] ?? mod.topics[ti + 1];
                                pendingFocus.current = prev?.uid ?? null;
                                updateModule(mod.uid, (c) => ({
                                  ...c,
                                  topics: c.topics.filter((t) => t.uid !== topic.uid),
                                }));
                              }
                            }}
                            className={`${inputCls} py-2 ${topicEmpty ? invalidCls : ""}`}
                          />
                          <div className="flex shrink-0 items-center sm:opacity-0 sm:transition-opacity sm:group-focus-within:opacity-100 sm:group-hover:opacity-100">
                            <button
                              type="button"
                              disabled={busy || ti === 0}
                              aria-label={`Move topic ${topic.name || ti + 1} up`}
                              className={iconBtnCls}
                              onClick={() =>
                                updateModule(mod.uid, (c) => ({ ...c, topics: move(c.topics, ti, ti - 1) }))
                              }
                            >
                              <Chevron />
                            </button>
                            <button
                              type="button"
                              disabled={busy || ti === mod.topics.length - 1}
                              aria-label={`Move topic ${topic.name || ti + 1} down`}
                              className={iconBtnCls}
                              onClick={() =>
                                updateModule(mod.uid, (c) => ({ ...c, topics: move(c.topics, ti, ti + 1) }))
                              }
                            >
                              <Chevron down />
                            </button>
                            <button
                              type="button"
                              disabled={busy}
                              aria-label={`Remove topic ${topic.name || ti + 1}`}
                              className={`${btnDangerGhostCls} p-1.5`}
                              onClick={() =>
                                updateModule(mod.uid, (c) => ({
                                  ...c,
                                  topics: c.topics.filter((t) => t.uid !== topic.uid),
                                }))
                              }
                            >
                              <Trash />
                            </button>
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                  <button
                    type="button"
                    disabled={busy || total >= MAX_TOPICS}
                    className={`${btnGhostCls} ml-6 text-xs text-accent`}
                    onClick={() => addTopic(mod.uid)}
                  >
                    + Add topic
                  </button>
                </div>
              </li>
            );
          })}
        </ol>
      )}

      {error && <ErrorBox message={error} />}
      {error && runningPlanId && (
        <Link href={`/plans/${runningPlanId}/run`} className="text-sm underline">
          Open running plan
        </Link>
      )}

      {/* Sticky action bar keeps the primary action reachable on long trees. */}
      <div className="sticky bottom-3 z-20 flex flex-col gap-3 rounded-2xl border border-line-strong bg-surface/95 p-3 shadow-pop backdrop-blur sm:flex-row sm:items-center sm:justify-between sm:p-4">
        <div className="flex min-w-0 flex-1 items-center gap-4">
          <div className="min-w-0 flex-1 sm:max-w-[16rem]">
            <div className="mb-1.5 flex items-baseline justify-between text-xs">
              <span aria-live="polite" className={`font-semibold tabular-nums ${over ? "text-bad" : "text-ink"}`}>
                {total} / {MAX_TOPICS} topics
              </span>
              <span className="text-ink-3">
                {over ? "Remove some" : dirty ? "Unsaved edits" : "Up to date"}
              </span>
            </div>
            <div
              role="progressbar"
              aria-valuenow={total}
              aria-valuemin={0}
              aria-valuemax={MAX_TOPICS}
              aria-label="Topic count"
              className="h-1.5 w-full overflow-hidden rounded-full bg-surface-2"
            >
              <div
                className={`h-full rounded-full transition-[width] duration-300 ${over ? "bg-bad" : "bg-ok"}`}
                style={{ width: `${pct}%` }}
              />
            </div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" disabled={busy || total >= MAX_TOPICS} className={btn2Cls} onClick={addModule}>
            + Module
          </button>
          <Link href="/new" className={`${btnGhostCls} ${busy ? "pointer-events-none opacity-50" : ""}`}>
            Cancel
          </Link>
          <button type="button" disabled={!valid || busy} onClick={onFind} className={btnCls}>
            {busy && (
              <span
                aria-hidden="true"
                className="h-4 w-4 animate-spin rounded-full border-2 border-accent-ink/30 border-t-accent-ink"
              />
            )}
            {busy ? "Starting search..." : "Find videos"}
            {!busy && <span aria-hidden="true">→</span>}
          </button>
        </div>
      </div>
      {!valid && !over && (
        <p className="-mt-3 text-center text-xs text-ink-3">
          Every module needs a name and at least one named topic.
        </p>
      )}
    </div>
  );
}
