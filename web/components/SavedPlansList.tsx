import Link from "next/link";
import { ApiError, listPlans, type Language, type Level, type PlanSummary } from "@/lib/api";
import { ErrorBox } from "@/components/ErrorBox";
import { btn2Cls, cardCls } from "@/components/ui";

const LEVEL_LABELS: Record<Level, string> = {
  beginner: "Beginner",
  interview: "Interview",
  deep: "Deep",
};

const LANGUAGE_LABELS: Record<Language, string> = {
  en: "English",
  hi: "Hindi",
  both: "English + Hindi",
};

function formatDate(raw: string): string {
  const date = new Date(raw);
  if (Number.isNaN(date.getTime())) {
    return "";
  }
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(date);
}

function formatBudget(hours: number | null): string | null {
  if (hours === null) return null;
  const rounded = Math.round(hours * 10) / 10;
  return `${rounded}h budget`;
}

export function SavedPlansLoading() {
  return (
    <section aria-label="Loading saved watch plans" className="space-y-3">
      <div className="h-5 w-40 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
      <div className="grid gap-3 sm:grid-cols-2">
        {[0, 1].map((idx) => (
          <div
            key={idx}
            className={`${cardCls} space-y-3 p-4 sm:p-5`}
          >
            <div className="flex items-center justify-between gap-3">
              <div className="h-4 w-2/3 animate-pulse rounded bg-slate-200 dark:bg-slate-800" />
              <div className="h-5 w-14 animate-pulse rounded-full bg-slate-200 dark:bg-slate-800" />
            </div>
            <div className="h-3.5 w-1/2 animate-pulse rounded bg-slate-100 dark:bg-slate-800/70" />
          </div>
        ))}
      </div>
    </section>
  );
}

export async function SavedPlansList() {
  let plans: PlanSummary[];

  try {
    plans = await listPlans();
  } catch (err) {
    const isUnauthorized = err instanceof ApiError && err.status === 401;
    return (
      <section aria-labelledby="saved-plans-heading" className="space-y-3">
        <h2
          id="saved-plans-heading"
          className="text-lg font-semibold tracking-tight text-slate-900 dark:text-slate-50"
        >
          Your watch plans
        </h2>
        <ErrorBox
          title="Could not load saved plans"
          message={err instanceof Error ? err.message : "Failed to load saved plans."}
        >
          {isUnauthorized ? (
            <Link href="/login" className={btn2Cls}>
              Sign in again
            </Link>
          ) : (
            <Link href="/" className={btn2Cls}>
              Retry
            </Link>
          )}
        </ErrorBox>
      </section>
    );
  }

  return (
    <section aria-labelledby="saved-plans-heading" className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2
          id="saved-plans-heading"
          className="text-lg font-semibold tracking-tight text-slate-900 dark:text-slate-50"
        >
          Your watch plans
        </h2>
        {plans.length > 0 && (
          <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium tabular-nums text-slate-600 dark:bg-slate-800 dark:text-slate-300">
            {plans.length}
          </span>
        )}
      </div>

      {plans.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white/60 p-6 text-center dark:border-slate-800 dark:bg-slate-900/40">
          <p className="text-sm font-medium text-slate-800 dark:text-slate-200">
            No saved watch plans yet
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Paste a syllabus above to create your first minimal YouTube watch plan.
          </p>
        </div>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2">
          {plans.map((plan) => {
            const href = plan.has_result
              ? `/plans/${plan.plan_id}`
              : `/plans/${plan.plan_id}/review`;
            const createdLabel = formatDate(plan.created_at);
            const budgetLabel = formatBudget(plan.budget_hours);

            return (
              <li key={plan.plan_id}>
                <Link
                  href={href}
                  className={`${cardCls} group flex h-full flex-col justify-between gap-3 p-4 transition-all hover:border-indigo-300 hover:shadow-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 sm:p-5 dark:hover:border-indigo-700`}
                >
                  <div className="space-y-2">
                    <div className="flex items-start justify-between gap-2.5">
                      <h3 className="line-clamp-2 text-sm font-semibold leading-snug text-slate-900 transition-colors group-hover:text-indigo-600 dark:text-slate-50 dark:group-hover:text-indigo-400">
                        {plan.title}
                      </h3>
                      <span
                        className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                          plan.has_result
                            ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900/70 dark:bg-emerald-950/50 dark:text-emerald-300"
                            : "border-slate-200 bg-slate-100 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
                        }`}
                      >
                        {plan.has_result ? "Ready" : "Draft"}
                      </span>
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
                      <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                        {LEVEL_LABELS[plan.level]}
                      </span>
                      <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                        {LANGUAGE_LABELS[plan.language]}
                      </span>
                      {budgetLabel && (
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                          {budgetLabel}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center justify-between gap-2 border-t border-slate-100 pt-2.5 text-xs dark:border-slate-800">
                    <span className="text-slate-500 dark:text-slate-400">
                      {createdLabel || "Saved plan"}
                    </span>
                    <span className="font-semibold text-indigo-600 group-hover:underline dark:text-indigo-400">
                      {plan.has_result ? "View watch plan →" : "Review topics →"}
                    </span>
                  </div>
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
