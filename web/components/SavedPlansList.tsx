import Link from "next/link";
import {
  ApiError,
  loginHref,
  listPlans,
  type Language,
  type Level,
  type PlanSummary,
  type ProgressSummary,
} from "@/lib/api";
import { ErrorBox } from "@/components/ErrorBox";
import { Meter } from "@/components/Meter";
import { fmtMinutes } from "@/lib/format";
import { btn2Cls, cardCls, chipCls } from "@/components/ui";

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
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "UTC",
  }).format(date);
}

function PlanProgress({ summary }: { summary: ProgressSummary }) {
  const handled = summary.items_done + summary.items_skipped;
  const pct = Math.round((handled / summary.items_total) * 100);
  return (
    <div className="space-y-1.5">
      <div className="flex items-baseline justify-between gap-2 text-xs">
        <span className="font-semibold text-ink-2">{pct}% complete</span>
        <span className="tabular-nums text-ink-3">
          {handled} / {summary.items_total} items
        </span>
      </div>
      <Meter value={handled} max={summary.items_total} label="Items done or skipped" tone="ok" />
      <p className="text-xs text-ink-3">
        {summary.remaining_minutes > 0
          ? `${fmtMinutes(summary.remaining_minutes)} video left, about ${fmtMinutes(
              summary.realistic_remaining_minutes,
            )} realistic`
          : `Planned ${fmtMinutes(summary.planned_minutes)}, realistic ${fmtMinutes(summary.realistic_total_minutes)}`}
      </p>
    </div>
  );
}

export function SavedPlansLoading() {
  return (
    <section aria-label="Loading saved plans" role="status" className="space-y-3">
      <div className="skeleton h-6 w-40" />
      <div className="grid gap-3 sm:grid-cols-2">
        {[0, 1].map((idx) => (
          <div key={idx} className="skeleton h-[118px] rounded-2xl" />
        ))}
      </div>
    </section>
  );
}

export async function SavedPlansList({
  limit,
  showTitle = true,
}: {
  limit?: number;
  showTitle?: boolean;
}) {
  let plans: PlanSummary[];

  try {
    plans = await listPlans();
  } catch (err) {
    const isUnauthorized = err instanceof ApiError && err.status === 401;
    return (
      <section aria-labelledby="saved-plans-heading" className="space-y-3">
        <h2 id="saved-plans-heading" className={showTitle ? "font-display text-xl font-semibold" : "sr-only"}>
          Your plans
        </h2>
        <ErrorBox
          title="Could not load your plans"
          message={err instanceof Error ? err.message : "Failed to load saved plans."}
        >
          {isUnauthorized ? (
            <Link href={loginHref("/plans")} className={btn2Cls}>
              Sign in again
            </Link>
          ) : (
            <Link href="/plans" className={btn2Cls}>
              Try again
            </Link>
          )}
        </ErrorBox>
      </section>
    );
  }

  const shown = limit ? plans.slice(0, limit) : plans;
  const hasMore = limit !== undefined && plans.length > limit;

  return (
    <section aria-labelledby="saved-plans-heading" className="space-y-4">
      <div className="flex items-center justify-between gap-2">
        <h2
          id="saved-plans-heading"
          className={showTitle ? "font-display text-xl font-semibold tracking-tight text-ink" : "sr-only"}
        >
          Recent plans
        </h2>
        {hasMore && (
          <Link href="/plans" className="text-sm font-medium text-accent hover:underline">
            View all {plans.length} →
          </Link>
        )}
      </div>

      {plans.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-line-strong p-8 text-center">
          <p className="text-sm font-medium text-ink">No plans yet</p>
          <p className="mt-1 text-sm text-ink-3">
            Paste a syllabus to create your first watch plan.
          </p>
          <Link href="/new" className={`${btn2Cls} mt-4`}>
            Create a plan
          </Link>
        </div>
      ) : (
        <ul className="grid gap-3 sm:grid-cols-2">
          {shown.map((plan, i) => {
            const href = plan.has_result
              ? `/plans/${plan.plan_id}`
              : `/plans/${plan.plan_id}/review`;
            const created = formatDate(plan.created_at);
            return (
              <li key={plan.plan_id} className="animate-rise" style={{ animationDelay: `${i * 40}ms` }}>
                <Link
                  href={href}
                  className={`${cardCls} group flex h-full flex-col justify-between gap-4 p-4 transition-[border-color,box-shadow] hover:border-accent-line hover:shadow-pop sm:p-5`}
                >
                  <div className="space-y-3">
                    <div className="flex items-start justify-between gap-3">
                      <h3 className="line-clamp-2 text-[15px] font-semibold leading-snug text-ink group-hover:text-accent">
                        {plan.title}
                      </h3>
                      <span
                        className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                          plan.has_result
                            ? "border-ok-line bg-ok-soft text-ok"
                            : "border-line-strong bg-surface-2 text-ink-3"
                        }`}
                      >
                        {plan.has_result ? "Ready" : "Draft"}
                      </span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={chipCls}>{LEVEL_LABELS[plan.level]}</span>
                      <span className={chipCls}>{LANGUAGE_LABELS[plan.language]}</span>
                      {plan.budget_hours !== null && (
                        <span className={chipCls}>{Math.round(plan.budget_hours * 10) / 10}h budget</span>
                      )}
                    </div>
                  </div>
                  {plan.progress && plan.progress.items_total > 0 && (
                    <PlanProgress summary={plan.progress} />
                  )}
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="text-ink-3">{created || "Saved plan"}</span>
                    <span className="font-semibold text-accent">
                      {plan.has_result ? "Open results" : "Continue"}
                      <span aria-hidden="true" className="ml-1 inline-block transition-transform group-hover:translate-x-0.5">
                        →
                      </span>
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
