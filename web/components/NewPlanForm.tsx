"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ApiError,
  createPlan,
  MAX_INPUT_CHARS,
  MAX_TOPICS,
  type Language,
  type Level,
} from "@/lib/api";
import { ErrorBox } from "@/components/ErrorBox";
import { btn2Cls, btnCls, cardCls, inputCls } from "@/components/ui";

const SAMPLE_SYLLABUS = `Module 1: Authentication & API Security
- Session cookies vs JWT
- Refresh token rotation and revocation
- OAuth 2.0 Authorization Code flow with PKCE

Module 2: Distributed Caching & Storage
- Cache-aside vs write-through patterns
- Redis eviction policies and hot key mitigation
- Database indexing with B-Trees vs LSM-Trees

Module 3: Reliability & Rate Limiting
- Token bucket vs sliding window rate limiters
- Idempotency keys and retry backoff`;

const LEVELS: ReadonlyArray<{
  value: Level;
  label: string;
  badge: string;
  description: string;
}> = [
  {
    value: "beginner",
    label: "Beginner",
    badge: "Depth 1",
    description: "Intuitive mental models, core terminology, and guided walkthroughs.",
  },
  {
    value: "interview",
    label: "Interview",
    badge: "Depth 2",
    description: "Practical trade-offs, design patterns, and common pitfalls.",
  },
  {
    value: "deep",
    label: "Deep",
    badge: "Depth 3",
    description: "Low-level internals, edge cases, and production-grade mechanics.",
  },
];

const LANGUAGES: ReadonlyArray<{ value: Language; label: string }> = [
  { value: "en", label: "English" },
  { value: "hi", label: "Hindi" },
  { value: "both", label: "Both" },
];

function validateBudget(raw: string): { hours: number | null; error: string | null } {
  const trimmed = raw.trim();
  if (trimmed === "") {
    return { hours: null, error: null };
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed) || parsed <= 0) {
    return { hours: null, error: "Enter a time budget greater than 0 hours (at least 0.05)." };
  }
  if (parsed > 1000) {
    return { hours: null, error: "Time budget cannot exceed 1,000 hours." };
  }
  return { hours: parsed, error: null };
}

export function NewPlanForm() {
  const router = useRouter();
  const [text, setText] = useState("");
  const [level, setLevel] = useState<Level>("interview");
  const [language, setLanguage] = useState<Language>("en");
  const [budget, setBudget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needsAuth, setNeedsAuth] = useState(false);

  const budgetCheck = validateBudget(budget);
  const budgetInvalid = budget.trim() !== "" && budgetCheck.error !== null;
  const trimmedText = text.trim();

  async function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (trimmedText === "") {
      setError("Paste a syllabus or study outline to continue.");
      return;
    }
    if (budgetCheck.error) {
      setError(budgetCheck.error);
      return;
    }

    setBusy(true);
    setError(null);
    setNeedsAuth(false);
    try {
      const plan = await createPlan({
        text: trimmedText,
        level,
        language,
        budget_hours: budgetCheck.hours,
      });
      router.push(`/plans/${plan.plan_id}/review`);
    } catch (err) {
      setNeedsAuth(err instanceof ApiError && err.status === 401);
      setError(err instanceof Error ? err.message : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className={`${cardCls} space-y-6 p-5 sm:p-7`} noValidate>
      <div>
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
          <label htmlFor="syllabus-text" className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            Syllabus or study outline
          </label>
          <div className="flex items-center gap-2">
            {text.length > 0 && (
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setText("");
                  setError(null);
                }}
                className="text-xs font-medium text-slate-500 transition-colors hover:text-slate-800 disabled:opacity-50 dark:text-slate-400 dark:hover:text-slate-200"
              >
                Clear
              </button>
            )}
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setText(SAMPLE_SYLLABUS);
                setError(null);
              }}
              className={`${btn2Cls} px-2.5 py-1 text-xs`}
            >
              Try sample syllabus
            </button>
          </div>
        </div>

        <textarea
          id="syllabus-text"
          required
          rows={10}
          maxLength={MAX_INPUT_CHARS}
          value={text}
          disabled={busy}
          onChange={(e) => setText(e.target.value)}
          className={`${inputCls} min-h-[210px] resize-y font-mono text-[13px] leading-relaxed`}
          placeholder={`Paste modules, bullet points, or a course outline...\n\nExample:\nModule 1: Auth\n- Sessions vs JWT\n- Refresh token rotation`}
        />

        <div className="mt-1.5 flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
          <span>Up to {MAX_TOPICS} topics will be extracted for review.</span>
          <span className="tabular-nums">
            {text.length.toLocaleString()} / {MAX_INPUT_CHARS.toLocaleString()}
          </span>
        </div>
      </div>

      <fieldset className="space-y-2.5" disabled={busy}>
        <legend className="text-sm font-semibold text-slate-900 dark:text-slate-100">
          Target depth
        </legend>
        <div className="grid gap-3 sm:grid-cols-3">
          {LEVELS.map((item) => {
            const selected = level === item.value;
            return (
              <label
                key={item.value}
                className={`relative flex cursor-pointer flex-col gap-1 rounded-xl border p-3.5 transition-all has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-indigo-500 ${
                  selected
                    ? "border-indigo-600 bg-indigo-50/70 ring-1 ring-indigo-600 dark:border-indigo-500 dark:bg-indigo-950/40 dark:ring-indigo-500"
                    : "border-slate-200 bg-white hover:border-slate-300 dark:border-slate-800 dark:bg-slate-950/40 dark:hover:border-slate-700"
                }`}
              >
                <input
                  type="radio"
                  name="level"
                  value={item.value}
                  checked={selected}
                  onChange={() => setLevel(item.value)}
                  className="sr-only"
                />
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                    {item.label}
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                      selected
                        ? "bg-indigo-600 text-white"
                        : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                    }`}
                  >
                    {item.badge}
                  </span>
                </div>
                <span className="text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                  {item.description}
                </span>
              </label>
            );
          })}
        </div>
      </fieldset>

      <div className="grid gap-5 sm:grid-cols-2">
        <fieldset className="space-y-2" disabled={busy}>
          <legend className="text-sm font-semibold text-slate-900 dark:text-slate-100">
            Video language
          </legend>
          <div className="grid grid-cols-3 gap-2">
            {LANGUAGES.map((item) => {
              const selected = language === item.value;
              return (
                <label
                  key={item.value}
                  className={`flex cursor-pointer items-center justify-center rounded-lg border px-3 py-2 text-sm font-medium transition-colors has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-indigo-500 ${
                    selected
                      ? "border-indigo-600 bg-indigo-50 text-indigo-700 dark:border-indigo-500 dark:bg-indigo-950/50 dark:text-indigo-300"
                      : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-950/50 dark:text-slate-300 dark:hover:bg-slate-800"
                  }`}
                >
                  <input
                    type="radio"
                    name="language"
                    value={item.value}
                    checked={selected}
                    onChange={() => setLanguage(item.value)}
                    className="sr-only"
                  />
                  {item.label}
                </label>
              );
            })}
          </div>
        </fieldset>

        <div className="space-y-2">
          <label
            htmlFor="budget"
            className="block text-sm font-semibold text-slate-900 dark:text-slate-100"
          >
            Time budget <span className="font-normal text-slate-500 dark:text-slate-400">(hours, optional)</span>
          </label>
          <input
            id="budget"
            type="number"
            min="0.05"
            max="1000"
            step="any"
            value={budget}
            disabled={busy}
            aria-invalid={budgetInvalid || undefined}
            aria-describedby={budgetInvalid ? "budget-error" : "budget-help"}
            onChange={(e) => setBudget(e.target.value)}
            placeholder="e.g. 2.5"
            className={`${inputCls} ${
              budgetInvalid ? "border-rose-500 focus-visible:outline-rose-500 dark:border-rose-500" : ""
            }`}
          />
          {budgetInvalid ? (
            <p id="budget-error" className="text-xs font-medium text-rose-600 dark:text-rose-400">
              {budgetCheck.error}
            </p>
          ) : (
            <p id="budget-help" className="text-xs text-slate-500 dark:text-slate-400">
              Leave blank to cover all topics without a cap.
            </p>
          )}
        </div>
      </div>

      {error && (
        <ErrorBox message={error}>
          {needsAuth && (
            <Link href="/login" className={btn2Cls}>
              Sign in
            </Link>
          )}
        </ErrorBox>
      )}

      <div className="flex flex-col gap-3 border-t border-slate-100 pt-4 sm:flex-row sm:items-center sm:justify-between dark:border-slate-800">
        <p className="text-xs text-slate-500 dark:text-slate-400">
          Next: review and edit the extracted modules before searching YouTube.
        </p>
        <button
          type="submit"
          disabled={busy || trimmedText === "" || budgetInvalid}
          className={btnCls}
        >
          {busy && (
            <span
              aria-hidden="true"
              className="h-4 w-4 animate-spin rounded-full border-2 border-white/40 border-t-white"
            />
          )}
          {busy ? "Parsing syllabus..." : "Parse syllabus →"}
        </button>
      </div>
    </form>
  );
}
