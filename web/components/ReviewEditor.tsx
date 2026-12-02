"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  MAX_TOPICS,
  runPlan,
  updateTopics,
  type PlanOut,
} from "@/lib/api";
import { ErrorBox } from "@/components/ErrorBox";
import { btn2Cls, btnCls, btnDangerGhostCls, cardCls, inputCls } from "@/components/ui";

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
  beginner: "Beginner (Depth 1)",
  interview: "Interview (Depth 2)",
  deep: "Deep (Depth 3)",
};

const LANG_LABELS: Record<PlanOut["language"], string> = {
  en: "English",
  hi: "Hindi",
  both: "English + Hindi",
};

function toDraftModules(plan: PlanOut): ModuleDraft[] {
  return plan.modules.map((m, i) => ({
    uid: `mod-${i}`,
    name: m.name,
    topics: m.topics.map((t, k) => ({
      uid: `top-${i}-${k}`,
      topic_id: t.topic_id,
      name: t.name,
    })),
  }));
}

export function ReviewEditor({ plan }: { plan: PlanOut }) {
  const router = useRouter();
  const nextUidRef = useRef(0);
  const nextUid = (prefix: string) => {
    nextUidRef.current += 1;
    return `${prefix}-${nextUidRef.current}`;
  };

  const [modules, setModules] = useState<ModuleDraft[]>(() => toDraftModules(plan));
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const total = modules.reduce((n, m) => n + m.topics.length, 0);
  const over = total > MAX_TOPICS;
  const pct = Math.min(100, Math.round((total / MAX_TOPICS) * 100));
  const valid =
    !over &&
    total > 0 &&
    modules.length > 0 &&
    modules.every(
      (m) =>
        m.name.trim().length > 0 &&
        m.topics.length > 0 &&
        m.topics.every((t) => t.name.trim().length > 0),
    );

  function mutateModules(updater: (prev: ModuleDraft[]) => ModuleDraft[]) {
    setModules(updater);
    setDirty(true);
    setError(null);
  }

  function updateModule(uid: string, fn: (m: ModuleDraft) => ModuleDraft) {
    mutateModules((prev) => prev.map((m) => (m.uid === uid ? fn(m) : m)));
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
            topics: m.topics.map((t) => ({
              topic_id: t.topic_id ?? null,
              name: t.name.trim(),
            })),
          })),
        });
        setDirty(false);
      }
      const { job_id } = await runPlan(plan.plan_id);
      router.push(`/plans/${plan.plan_id}/run?job=${encodeURIComponent(job_id)}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
        <div className="space-y-1.5">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-50">
            {plan.title}
          </h1>
          <div className="flex flex-wrap items-center gap-2 text-xs font-medium">
            <span className="rounded-full bg-indigo-50 px-2.5 py-1 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300">
              {LEVEL_LABELS[plan.level]}
            </span>
            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
              {LANG_LABELS[plan.language]}
            </span>
            {plan.budget_hours !== null && (
              <span className="rounded-full bg-amber-50 px-2.5 py-1 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                Budget: {plan.budget_hours}h
              </span>
            )}
          </div>
        </div>
        <Link href="/" className={btn2Cls}>
          ← New plan
        </Link>
      </div>

      <div className={`${cardCls} p-4`}>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-sm">
          <span className="font-medium text-slate-700 dark:text-slate-300">
            Topics in plan
          </span>
          <span
            aria-live="polite"
            className={`font-semibold tabular-nums ${
              over
                ? "text-rose-600 dark:text-rose-400"
                : "text-slate-900 dark:text-slate-100"
            }`}
          >
            {total} / {MAX_TOPICS} topics
            {over ? " — remove topics to continue" : ""}
          </span>
        </div>
        <div
          role="progressbar"
          aria-valuenow={total}
          aria-valuemin={0}
          aria-valuemax={MAX_TOPICS}
          aria-label="Topic count limit"
          className="h-2 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"
        >
          <div
            className={`h-full transition-all duration-300 ${
              over ? "bg-rose-500" : total > 0 ? "bg-emerald-500" : "bg-slate-300"
            }`}
            style={{ width: `${pct}%` }}
          />
        </div>
      </div>

      {modules.length === 0 ? (
        <div className={`${cardCls} space-y-3 p-8 text-center`}>
          <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
            No modules left in this plan
          </p>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Add at least one module with one topic before searching YouTube.
          </p>
          <button
            type="button"
            disabled={busy}
            className={btn2Cls}
            onClick={() =>
              mutateModules(() => [
                {
                  uid: nextUid("mod"),
                  name: "Module 1",
                  topics: [{ uid: nextUid("top"), topic_id: null, name: "" }],
                },
              ])
            }
          >
            + Add module
          </button>
        </div>
      ) : (
        <div className="space-y-4">
          {modules.map((mod, modIndex) => {
            const modEmpty = mod.name.trim() === "";
            return (
              <section key={mod.uid} className={`${cardCls} p-4 sm:p-5`}>
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  <span className="inline-flex h-6 min-w-6 items-center justify-center rounded-md bg-slate-100 px-1.5 text-xs font-semibold text-slate-600 dark:bg-slate-800 dark:text-slate-300">
                    {modIndex + 1}
                  </span>
                  <div className="min-w-0 flex-1">
                    <input
                      aria-label={`Module ${modIndex + 1} name`}
                      value={mod.name}
                      disabled={busy}
                      maxLength={200}
                      placeholder="Module name"
                      onChange={(e) =>
                        updateModule(mod.uid, (curr) => ({ ...curr, name: e.target.value }))
                      }
                      className={`${inputCls} font-semibold ${
                        modEmpty ? "border-rose-400 dark:border-rose-500" : ""
                      }`}
                    />
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    className={btnDangerGhostCls}
                    onClick={() =>
                      mutateModules((prev) => prev.filter((item) => item.uid !== mod.uid))
                    }
                  >
                    Delete module
                  </button>
                </div>

                {mod.topics.length === 0 ? (
                  <p className="mb-3 rounded-lg border border-dashed border-slate-200 px-3 py-2 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
                    This module has no topics. Add a topic below or delete the module.
                  </p>
                ) : (
                  <ul className="mb-3 space-y-2 border-l-2 border-slate-100 pl-3 sm:pl-4 dark:border-slate-800">
                    {mod.topics.map((topic, topicIndex) => {
                      const topicEmpty = topic.name.trim() === "";
                      return (
                        <li key={topic.uid} className="flex items-center gap-2">
                          <input
                            aria-label={`Topic ${topicIndex + 1} in module ${modIndex + 1}`}
                            value={topic.name}
                            disabled={busy}
                            maxLength={200}
                            placeholder="Topic name"
                            onChange={(e) => {
                              const nextName = e.target.value;
                              updateModule(mod.uid, (curr) => ({
                                ...curr,
                                topics: curr.topics.map((t) =>
                                  t.uid === topic.uid
                                    ? {
                                        ...t,
                                        name: nextName,
                                        // Clear stale slug when renamed so tagging isn't biased.
                                        topic_id: nextName !== t.name ? null : t.topic_id,
                                      }
                                    : t,
                                ),
                              }));
                            }}
                            className={`${inputCls} ${
                              topicEmpty ? "border-rose-400 dark:border-rose-500" : ""
                            }`}
                          />
                          <button
                            type="button"
                            disabled={busy}
                            aria-label={`Delete topic ${topic.name || topicIndex + 1}`}
                            className={btnDangerGhostCls}
                            onClick={() =>
                              updateModule(mod.uid, (curr) => ({
                                ...curr,
                                topics: curr.topics.filter((t) => t.uid !== topic.uid),
                              }))
                            }
                          >
                            Remove
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                )}

                <button
                  type="button"
                  disabled={busy || total >= MAX_TOPICS}
                  className={`${btn2Cls} px-2.5 py-1.5 text-xs`}
                  onClick={() =>
                    updateModule(mod.uid, (curr) => ({
                      ...curr,
                      topics: [
                        ...curr.topics,
                        { uid: nextUid("top"), topic_id: null, name: "" },
                      ],
                    }))
                  }
                >
                  + Add topic
                </button>
              </section>
            );
          })}
        </div>
      )}

      {error && <ErrorBox message={error} />}

      <div className="flex flex-col gap-3 border-t border-slate-200 pt-5 sm:flex-row sm:items-center sm:justify-between dark:border-slate-800">
        <button
          type="button"
          disabled={busy || total >= MAX_TOPICS}
          className={btn2Cls}
          onClick={() =>
            mutateModules((prev) => [
              ...prev,
              {
                uid: nextUid("mod"),
                name: `Module ${prev.length + 1}`,
                topics: [{ uid: nextUid("top"), topic_id: null, name: "" }],
              },
            ])
          }
        >
          + Add module
        </button>

        <div className="flex flex-col items-start gap-2 sm:items-end">
          <button
            type="button"
            disabled={!valid || busy}
            onClick={onFind}
            className={btnCls}
          >
            {busy && (
              <span
                aria-hidden="true"
                className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white"
              />
            )}
            {busy ? "Starting video search..." : "Find videos →"}
          </button>
          {!valid && !over && (
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Every module needs a name and at least one named topic.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
