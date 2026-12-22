"use client";

import { useEffect, useId, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  ApiError,
  createPlan,
  loginHref,
  MAX_INPUT_CHARS,
  MAX_TOPICS,
  type Language,
  type Level,
} from "@/lib/api";
import { loadPlanDefaults } from "@/lib/prefs";
import { ErrorBox } from "@/components/ErrorBox";
import { btn2Cls, btnCls, btnGhostCls, cardCls, inputCls } from "@/components/ui";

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
  const uid = useId();
  const [text, setText] = useState("");
  const [level, setLevel] = useState<Level>("interview");
  const [language, setLanguage] = useState<Language>("en");
  const [budget, setBudget] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [needsAuth, setNeedsAuth] = useState(false);

  useEffect(() => {
    const d = loadPlanDefaults();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- prefill from localStorage after hydration
    if (d.level) setLevel(d.level);
    if (d.language) setLanguage(d.language);
    if (d.budgetHours) setBudget(d.budgetHours);
  }, []);

  const budgetCheck = validateBudget(budget);
  const budgetInvalid = budget.trim() !== "" && budgetCheck.error !== null;
  const trimmedText = text.trim();
  const lineCount = trimmedText === "" ? 0 : trimmedText.split(/\r?\n/).filter((l) => l.trim()).length;
  const nearLimit = text.length > MAX_INPUT_CHARS * 0.9;

  async function submit() {
    if (busy) return;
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

  function onSubmit(e: React.FormEvent) {
    e.preventDefault();
    void submit();
  }

  const legendCls = "text-sm font-semibold text-ink";

  return (
    <form onSubmit={onSubmit} className={`${cardCls} animate-rise space-y-7 p-5 sm:p-8`} noValidate>
      <div>
        <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
          <label htmlFor={`${uid}-text`} className={legendCls}>
            Your syllabus or study plan
          </label>
          <div className="flex items-center gap-1">
            {text.length > 0 && (
              <button
                type="button"
                disabled={busy}
                onClick={() => {
                  setText("");
                  setError(null);
                }}
                className={`${btnGhostCls} px-2 py-1 text-xs`}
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
              <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="h-3.5 w-3.5 text-accent">
                <path d="M11.3 1.05a.75.75 0 0 1 .4.84L10.5 7h4.75a.75.75 0 0 1 .58 1.23l-7 8.5a.75.75 0 0 1-1.31-.67L8.7 11H4.75a.75.75 0 0 1-.58-1.23l6.5-8.5a.75.75 0 0 1 .63-.22Z" />
              </svg>
              Use a sample plan
            </button>
          </div>
        </div>

        <textarea
          id={`${uid}-text`}
          required
          rows={11}
          maxLength={MAX_INPUT_CHARS}
          value={text}
          disabled={busy}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
              e.preventDefault();
              void submit();
            }
          }}
          aria-describedby={`${uid}-hint`}
          className={`${inputCls} min-h-[240px] resize-y font-mono text-[13px] leading-relaxed`}
          placeholder={`Paste modules, bullet points or a course outline.\n\nModule 1: Auth\n- Sessions vs JWT\n- Refresh token rotation`}
        />

        <div
          id={`${uid}-hint`}
          className="mt-2 flex flex-wrap items-center justify-between gap-x-4 gap-y-1 text-xs text-ink-3"
        >
          <span>
            {lineCount > 0 ? `${lineCount} lines. ` : ""}Up to {MAX_TOPICS} topics are extracted.
            You can edit them next.
          </span>
          <span className={`tabular-nums ${nearLimit ? "font-semibold text-warn" : ""}`}>
            {text.length.toLocaleString()} / {MAX_INPUT_CHARS.toLocaleString()}
          </span>
        </div>
      </div>

      <fieldset className="space-y-3" disabled={busy}>
        <legend className={legendCls}>How deep do you need to go?</legend>
        <div className="grid gap-3 sm:grid-cols-3">
          {LEVELS.map((item) => {
            const selected = level === item.value;
            return (
              <label
                key={item.value}
                className={`relative flex cursor-pointer flex-col gap-1.5 rounded-xl border p-4 transition-all has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent ${
                  selected
                    ? "border-accent bg-accent-soft ring-1 ring-accent"
                    : "border-line-strong bg-surface hover:border-ink-3"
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
                  <span className="text-sm font-semibold text-ink">{item.label}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                      selected ? "bg-accent text-accent-ink" : "bg-surface-2 text-ink-3"
                    }`}
                  >
                    {item.badge}
                  </span>
                </div>
                <span className="text-xs leading-relaxed text-ink-2">{item.description}</span>
              </label>
            );
          })}
        </div>
      </fieldset>

      <div className="grid gap-6 sm:grid-cols-2">
        <fieldset className="space-y-2.5" disabled={busy}>
          <legend className={legendCls}>Video language</legend>
          <div className="grid grid-cols-3 gap-1 rounded-xl bg-surface-2 p-1">
            {LANGUAGES.map((item) => {
              const selected = language === item.value;
              return (
                <label
                  key={item.value}
                  className={`flex cursor-pointer items-center justify-center rounded-lg px-3 py-2 text-sm font-medium transition-colors has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent ${
                    selected ? "bg-surface text-ink shadow-card" : "text-ink-2 hover:text-ink"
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

        <div className="space-y-2.5">
          <label htmlFor={`${uid}-budget`} className={`block ${legendCls}`}>
            Time budget <span className="font-normal text-ink-3">(hours, optional)</span>
          </label>
          <input
            id={`${uid}-budget`}
            type="number"
            inputMode="decimal"
            min="0.05"
            max="1000"
            step="any"
            value={budget}
            disabled={busy}
            aria-invalid={budgetInvalid || undefined}
            aria-describedby={`${uid}-budget-msg`}
            onChange={(e) => setBudget(e.target.value)}
            placeholder="e.g. 2.5"
            className={`${inputCls} ${budgetInvalid ? "border-bad hover:border-bad focus-visible:outline-bad" : ""}`}
          />
          <p
            id={`${uid}-budget-msg`}
            className={`text-xs ${budgetInvalid ? "font-medium text-bad" : "text-ink-3"}`}
          >
            {budgetInvalid ? budgetCheck.error : "Leave blank to cover everything with no cap."}
          </p>
        </div>
      </div>

      {error && (
        <ErrorBox message={error}>
          {needsAuth && (
            <Link href={loginHref("/new")} className={btn2Cls}>
              Sign in
            </Link>
          )}
        </ErrorBox>
      )}

      <div className="flex flex-col gap-3 border-t border-line pt-5 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-xs text-ink-3">
          Next you review the extracted topics before any YouTube search runs.{" "}
          <kbd className="hidden rounded border border-line-strong bg-surface-2 px-1.5 py-0.5 font-mono text-[10px] sm:inline">
            Ctrl+Enter
          </kbd>
        </p>
        <button
          type="submit"
          disabled={busy || trimmedText === "" || budgetInvalid}
          className={btnCls}
        >
          {busy && (
            <span
              aria-hidden="true"
              className="h-4 w-4 animate-spin rounded-full border-2 border-accent-ink/30 border-t-accent-ink"
            />
          )}
          {busy ? "Reading your syllabus..." : "Extract topics"}
          {!busy && <span aria-hidden="true">→</span>}
        </button>
      </div>
    </form>
  );
}
