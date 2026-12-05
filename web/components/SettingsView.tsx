"use client";

import { useEffect, useId, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { createSupabaseBrowserClient } from "@/lib/supabase/client";
import { ThemeIcon } from "@/components/ThemeToggle";
import { IntegrationsSection } from "@/components/IntegrationsSection";
import { btn2Cls, btnCls, cardCls, inputCls } from "@/components/ui";
import {
  loadPlanDefaults,
  savePlanDefaults,
  useReduceMotion,
  useTheme,
  type Theme,
} from "@/lib/prefs";
import {
  ApiError,
  getCalibration,
  resetCalibration,
  type Calibration,
  type Language,
  type Level,
} from "@/lib/api";

const THEMES: ReadonlyArray<{ value: Theme; label: string }> = [
  { value: "system", label: "System" },
  { value: "light", label: "Light" },
  { value: "dark", label: "Dark" },
];
const LEVELS: ReadonlyArray<{ value: Level; label: string }> = [
  { value: "beginner", label: "Beginner" },
  { value: "interview", label: "Interview" },
  { value: "deep", label: "Deep" },
];
const LANGS: ReadonlyArray<{ value: Language; label: string }> = [
  { value: "en", label: "English" },
  { value: "hi", label: "Hindi" },
  { value: "both", label: "Both" },
];

const segCls =
  "flex cursor-pointer items-center justify-center gap-2 rounded-lg border border-line-strong bg-surface px-3 py-2 text-sm font-medium text-ink-2 transition-colors hover:bg-surface-2 has-[:checked]:border-accent has-[:checked]:bg-accent-soft has-[:checked]:text-ink has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-accent";

function Segmented<T extends string>({
  name,
  legend,
  value,
  options,
  onChange,
  icons,
}: {
  name: string;
  legend: string;
  value: T;
  options: ReadonlyArray<{ value: T; label: string }>;
  onChange: (v: T) => void;
  icons?: boolean;
}) {
  return (
    <fieldset>
      <legend className="mb-2 text-sm font-semibold text-ink">{legend}</legend>
      <div className="grid grid-cols-3 gap-2">
        {options.map((o) => (
          <label key={o.value} className={segCls}>
            <input
              type="radio"
              name={name}
              value={o.value}
              checked={value === o.value}
              onChange={() => onChange(o.value)}
              className="sr-only"
            />
            {icons && <ThemeIcon theme={o.value as unknown as Theme} />}
            {o.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section className={`${cardCls} space-y-5 p-5 sm:p-6`}>
      <div className="space-y-1">
        <h2 className="font-display text-xl font-semibold text-ink">{title}</h2>
        {hint && <p className="text-sm text-ink-3">{hint}</p>}
      </div>
      {children}
    </section>
  );
}

function CalibrationSection() {
  const [cal, setCal] = useState<Calibration | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirming, setConfirming] = useState(false);

  useEffect(() => {
    const ctrl = new AbortController();
    getCalibration(ctrl.signal)
      .then(setCal)
      .catch((err: unknown) => {
        if (!ctrl.signal.aborted) {
          setError(err instanceof ApiError ? err.message : "Could not load your pace.");
        }
      });
    return () => ctrl.abort();
  }, []);

  async function reset() {
    setBusy(true);
    setError(null);
    try {
      setCal(await resetCalibration());
      setConfirming(false);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not reset your pace.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Section
      title="Study pace"
      hint="Realistic time = video time × this ratio. It starts at 1.4 and adjusts each time you log minutes on a finished item."
    >
      {cal === null && !error ? (
        <div role="status" className="skeleton h-10 w-48">
          <span className="sr-only">Loading</span>
        </div>
      ) : cal ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm text-ink-2">
            Current ratio{" "}
            <span className="font-display text-2xl font-semibold tabular-nums text-ink">
              ×{cal.ratio.toFixed(2)}
            </span>{" "}
            <span className="text-ink-3">
              from {cal.samples} logged item{cal.samples === 1 ? "" : "s"}
            </span>
          </p>
          {confirming ? (
            <div className="flex gap-2">
              <button type="button" disabled={busy} onClick={() => void reset()} className={btnCls}>
                {busy ? "Resetting..." : "Reset to ×1.40"}
              </button>
              <button type="button" disabled={busy} onClick={() => setConfirming(false)} className={btn2Cls}>
                Cancel
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setConfirming(true)}
              disabled={cal.samples === 0 && cal.ratio === 1.4}
              className={btn2Cls}
            >
              Reset
            </button>
          )}
        </div>
      ) : null}
      {error && (
        <p role="alert" className="text-sm text-bad">
          {error}
        </p>
      )}
    </Section>
  );
}

export function SettingsView({
  authConfigured,
  signedIn,
  email,
}: {
  authConfigured: boolean;
  signedIn: boolean;
  email: string | null;
}) {
  const uid = useId();
  const router = useRouter();
  const [theme, setTheme] = useTheme();
  const [reduce, setReduce] = useReduceMotion();
  const [level, setLevel] = useState<Level>("interview");
  const [language, setLanguage] = useState<Language>("en");
  const [budget, setBudget] = useState("");
  const [saved, setSaved] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const d = loadPlanDefaults();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- read localStorage after hydration
    if (d.level) setLevel(d.level);
    if (d.language) setLanguage(d.language);
    if (d.budgetHours) setBudget(d.budgetHours);
  }, []);

  function persist(next: { level: Level; language: Language; budget: string }) {
    savePlanDefaults({ level: next.level, language: next.language, budgetHours: next.budget.trim() });
    setSaved(true);
  }

  async function signOut() {
    setBusy(true);
    try {
      await createSupabaseBrowserClient().auth.signOut();
      router.replace("/login");
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  const budgetNum = Number(budget);
  const budgetBad = budget.trim() !== "" && (!Number.isFinite(budgetNum) || budgetNum <= 0 || budgetNum > 1000);

  return (
    <div className="space-y-6">
      <Section title="Appearance" hint="System follows your device setting.">
        <Segmented name={`${uid}-theme`} legend="Theme" value={theme} options={THEMES} onChange={setTheme} icons />
      </Section>

      <Section title="Plan defaults" hint="Prefill the new plan form.">
        <Segmented
          name={`${uid}-level`}
          legend="Default level"
          value={level}
          options={LEVELS}
          onChange={(v) => {
            setLevel(v);
            persist({ level: v, language, budget });
          }}
        />
        <Segmented
          name={`${uid}-lang`}
          legend="Language"
          value={language}
          options={LANGS}
          onChange={(v) => {
            setLanguage(v);
            persist({ level, language: v, budget });
          }}
        />
        <div>
          <label htmlFor={`${uid}-budget`} className="mb-2 block text-sm font-semibold text-ink">
            Budget hours <span className="font-normal text-ink-3">(optional)</span>
          </label>
          <input
            id={`${uid}-budget`}
            type="number"
            inputMode="decimal"
            min="0"
            step="any"
            value={budget}
            aria-invalid={budgetBad}
            aria-describedby={budgetBad ? `${uid}-budget-err` : undefined}
            onChange={(e) => {
              setBudget(e.target.value);
              const n = Number(e.target.value);
              if (e.target.value.trim() === "" || (Number.isFinite(n) && n > 0 && n <= 1000)) {
                persist({ level, language, budget: e.target.value });
              }
            }}
            placeholder="No limit"
            className={`${inputCls} max-w-[10rem]`}
          />
          {budgetBad && (
            <p id={`${uid}-budget-err`} className="mt-1.5 text-xs text-bad">
              Enter a number between 0 and 1,000.
            </p>
          )}
        </div>
        <p role="status" className="min-h-4 text-xs text-ok">
          {saved ? "Saved." : ""}
        </p>
      </Section>

      {(signedIn || !authConfigured) && <CalibrationSection />}

      {(signedIn || !authConfigured) && <IntegrationsSection />}

      <Section title="Motion">
        <label className="flex cursor-pointer items-start gap-3">
          <input
            type="checkbox"
            checked={reduce}
            onChange={(e) => setReduce(e.target.checked)}
            className="mt-1 h-4 w-4 accent-[var(--accent)]"
          />
          <span>
            <span className="block text-sm font-semibold text-ink">Reduce motion</span>
            <span className="block text-sm text-ink-3">Turn off animations and transitions.</span>
          </span>
        </label>
      </Section>

      <Section title="Account">
        {signedIn && authConfigured ? (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-ink-2">
              Signed in as <span className="font-semibold text-ink">{email ?? "unknown"}</span>
            </p>
            <button type="button" disabled={busy} onClick={() => void signOut()} className={btn2Cls}>
              {busy ? "Signing out..." : "Sign out"}
            </button>
          </div>
        ) : authConfigured ? (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-ink-2">You are not signed in.</p>
            <Link href="/login?next=/settings" className={btnCls}>
              Sign in
            </Link>
          </div>
        ) : (
          <p className="text-sm text-ink-2">Accounts are not enabled on this deployment.</p>
        )}
      </Section>
    </div>
  );
}
