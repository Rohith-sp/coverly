import { redirect } from "next/navigation";
import type { Metadata } from "next";
import Link from "next/link";
import {
  ApiError,
  loginHref,
  getPlan,
  getResult,
  type PlanOut,
  type UncoveredReason,
  type UncoveredTopic,
} from "@/lib/api";
import { ErrorBox } from "@/components/ErrorBox";
import { ResultActions } from "@/components/ResultActions";
import { StudyResult } from "@/components/StudyResult";
import { StepIndicator } from "@/components/StepIndicator";
import { btn2Cls, btnCls, cardCls, eyebrowCls, h1Cls } from "@/components/ui";
import { buildMarkdown, fmtMinutes, startLink } from "@/lib/format";
import { DEFAULT_RATIO } from "@/lib/study";

export const metadata: Metadata = { title: "Your watch plan" };
export const dynamic = "force-dynamic";

const UNCOVERED_META: ReadonlyArray<{
  reason: UncoveredReason;
  tone: string;
  title: string;
  hint: string;
}> = [
  {
    reason: "over budget",
    tone: "border-warn-line bg-warn-soft text-warn",
    title: "Over budget",
    hint: "Left out to stay inside your time budget. Raise the budget or drop lower-priority topics.",
  },
  {
    reason: "below required depth",
    tone: "border-info-line bg-info-soft text-info",
    title: "Not deep enough",
    hint: "Videos exist, but none go as deep as your target level. Lower the level or reword the topic.",
  },
  {
    reason: "no candidates found",
    tone: "border-line-strong bg-surface-2 text-ink-2",
    title: "Nothing found",
    hint: "No usable videos turned up. Try a broader, more standard name for the topic.",
  },
];

function Stat({ label, children, note }: { label: string; children: React.ReactNode; note?: React.ReactNode }) {
  return (
    <div className={`${cardCls} flex flex-col justify-between gap-2 p-4 sm:p-5`}>
      <p className={eyebrowCls}>{label}</p>
      <div className="font-display text-3xl font-semibold tabular-nums leading-none text-ink">{children}</div>
      {note && <div className="text-xs text-ink-3">{note}</div>}
    </div>
  );
}

function CoverageRing({ pct }: { pct: number }) {
  const r = 26;
  const c = 2 * Math.PI * r;
  return (
    <svg viewBox="0 0 64 64" className="h-16 w-16 shrink-0 -rotate-90" aria-hidden="true">
      <circle cx="32" cy="32" r={r} fill="none" strokeWidth="7" className="stroke-surface-2" />
      <circle
        cx="32"
        cy="32"
        r={r}
        fill="none"
        strokeWidth="7"
        strokeLinecap="round"
        strokeDasharray={c}
        strokeDashoffset={c * (1 - pct / 100)}
        className={pct === 100 ? "stroke-ok" : "stroke-accent"}
      />
    </svg>
  );
}

export default async function ResultPage({ params }: PageProps<"/plans/[id]">) {
  const { id } = await params;

  // Fetch in parallel: no waterfall between result and plan metadata.
  const [resultSettled, planSettled] = await Promise.allSettled([getResult(id), getPlan(id)]);

  if (resultSettled.status === "rejected") {
    const err = resultSettled.reason;
    if (err instanceof ApiError && err.status === 401) {
      redirect(loginHref(`/plans/${id}`));
    }
    if (err instanceof ApiError && (err.status === 404 || err.status === 409)) {
      return (
        <div className="mx-auto max-w-3xl space-y-8">
          <StepIndicator current={2} planId={id} />
          <div className={`${cardCls} space-y-4 p-8`}>
            <h1 className="font-display text-2xl font-semibold text-ink">No results yet</h1>
            <p className="text-sm leading-relaxed text-ink-2">
              This plan has not finished a run. Review your topics and start the video search.
            </p>
            <div className="flex flex-wrap gap-2.5">
              <Link href={`/plans/${id}/review`} className={btnCls}>
                Review topics
              </Link>
              <Link href="/new" className={btn2Cls}>
                New plan
              </Link>
            </div>
          </div>
        </div>
      );
    }
    return (
      <div className="mx-auto max-w-3xl space-y-8">
        <StepIndicator current={3} planId={id} />
        <ErrorBox
          title="Could not load your watch plan"
          message={err instanceof Error ? err.message : "Failed to load result."}
        >
          <Link href={`/plans/${id}`} className={btn2Cls}>
            Try again
          </Link>
          <Link href={`/plans/${id}/review`} className={btn2Cls}>
            Back to review
          </Link>
        </ErrorBox>
      </div>
    );
  }

  const result = resultSettled.value;
  const plan: PlanOut | null = planSettled.status === "fulfilled" ? planSettled.value : null;
  const title = plan?.title ?? "Your watch plan";
  const budgetHours = plan?.budget_hours ?? null;

  const { items, uncovered, coverage, total_minutes } = result;
  const pct = coverage.total > 0 ? Math.min(100, Math.round((coverage.covered / coverage.total) * 100)) : 0;
  const uniqueVideos = new Set(items.map((i) => i.video_id)).size;
  const budgetMin = budgetHours !== null ? budgetHours * 60 : null;
  const budgetPct = budgetMin ? Math.min(100, Math.round((total_minutes / budgetMin) * 100)) : 0;
  const overBudget = budgetMin !== null && total_minutes > budgetMin;

  const markdown = buildMarkdown(title, result, budgetHours);
  const links = items.map((i) => startLink(i)).filter((l): l is string => l !== null);

  const groups = UNCOVERED_META.map((meta) => ({
    ...meta,
    topics: uncovered.filter((u): u is UncoveredTopic => u.reason === meta.reason),
  })).filter((g) => g.topics.length > 0);

  return (
    <div className="space-y-8">
      <StepIndicator current={3} planId={id} />

      <div className="flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
        <div className="min-w-0 space-y-2">
          <h1 className={h1Cls}>{title}</h1>
          <p className="text-sm text-ink-2">
            {items.length > 0
              ? "Watch these ranges top to bottom. They follow your syllabus order."
              : "No watchable ranges were found for this plan."}
          </p>
        </div>
        <ResultActions planId={id} markdown={markdown} links={links} />
      </div>

      <section aria-label="Summary" className="grid gap-3 sm:grid-cols-3">
        <Stat
          label="Total watch time"
          note={
            budgetMin !== null ? (
              <div className="space-y-1.5">
                <div
                  role="progressbar"
                  aria-valuenow={Math.min(total_minutes, budgetMin)}
                  aria-valuemin={0}
                  aria-valuemax={budgetMin}
                  aria-label="Watch time against budget"
                  className="h-1.5 w-full overflow-hidden rounded-full bg-surface-2"
                >
                  <div
                    className={`h-full rounded-full ${overBudget ? "bg-bad" : "bg-accent"}`}
                    style={{ width: `${budgetPct}%` }}
                  />
                </div>
                <p className={overBudget ? "font-medium text-bad" : ""}>
                  {overBudget ? "Over" : "Within"} your {budgetHours}h budget
                </p>
              </div>
            ) : (
              "No budget set"
            )
          }
        >
          {fmtMinutes(total_minutes)}
        </Stat>

        <div className={`${cardCls} flex items-center gap-4 p-4 sm:p-5`}>
          <CoverageRing pct={pct} />
          <div className="min-w-0 space-y-1">
            <p className={eyebrowCls}>Topics covered</p>
            <p className="font-display text-3xl font-semibold tabular-nums leading-none text-ink">
              {coverage.covered}
              <span className="text-lg text-ink-3"> / {coverage.total}</span>
            </p>
            <p className="text-xs text-ink-3">
              {pct}% coverage
              <span className="sr-only"> of topics</span>
            </p>
          </div>
        </div>

        <Stat
          label="Segments"
          note={`${uniqueVideos} ${uniqueVideos === 1 ? "video" : "videos"} in total`}
        >
          {items.length}
        </Stat>
      </section>

      {result.warnings && result.warnings.length > 0 && (
        <aside
          role="note"
          aria-label="Notices about this result"
          className="rounded-lg border border-line bg-surface-2/60 px-4 py-3 text-xs leading-relaxed text-ink-3"
        >
          <ul className="space-y-1">
            {result.warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </aside>
      )}

      {items.length === 0 ? (
        <section className={`${cardCls} space-y-4 p-10 text-center`}>
          <h2 className="font-display text-xl font-semibold text-ink">Nothing to watch yet</h2>
          <p className="mx-auto max-w-md text-sm leading-relaxed text-ink-2">
            No candidate transcript met your depth and budget limits for {uncovered.length}{" "}
            topic{uncovered.length === 1 ? "" : "s"}. Loosen the level or budget, or rename the
            topics and run again.
          </p>
          <div className="flex flex-wrap justify-center gap-2.5">
            <Link href={`/plans/${id}/review`} className={btnCls}>
              Edit topics and re-run
            </Link>
            <Link href="/new" className={btn2Cls}>
              New plan
            </Link>
          </div>
        </section>
      ) : (
        <StudyResult
          planId={id}
          items={items}
          initialProgress={result.progress ?? []}
          initialRatio={result.calibration?.ratio ?? DEFAULT_RATIO}
        />
      )}

      {groups.length > 0 && (
        <section aria-labelledby="uncovered-heading" className={`${cardCls} space-y-5 p-5 sm:p-6`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 id="uncovered-heading" className="font-display text-xl font-semibold text-ink">
              Not covered ({uncovered.length})
            </h2>
            <Link href={`/plans/${id}/review`} className="text-sm font-medium text-accent hover:underline">
              Adjust topics →
            </Link>
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            {groups.map((g) => (
              <div key={g.reason} className="space-y-3 rounded-xl border border-line bg-surface-2/50 p-4">
                <div className="space-y-1.5">
                  <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-semibold ${g.tone}`}>
                    {g.title} · {g.topics.length}
                  </span>
                  <p className="text-xs leading-relaxed text-ink-3">{g.hint}</p>
                </div>
                <ul className="space-y-1.5 text-sm">
                  {g.topics.map((u) => (
                    <li key={u.topic_id} className="flex flex-wrap items-baseline justify-between gap-x-3">
                      <span className="font-medium text-ink">{u.name}</span>
                      <span className="text-xs text-ink-3">{u.module}</span>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
