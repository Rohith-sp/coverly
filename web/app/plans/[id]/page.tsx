import Link from "next/link";
import {
  ApiError,
  getPlan,
  getResult,
  type Depth,
  type PlanOut,
  type ResultOut,
  type UncoveredReason,
  type UncoveredTopic,
} from "@/lib/api";
import { ErrorBox } from "@/components/ErrorBox";
import { ResultActions } from "@/components/ResultActions";
import { StepIndicator } from "@/components/StepIndicator";
import { btn2Cls, btnCls, cardCls } from "@/components/ui";

export const dynamic = "force-dynamic";

const ALLOWED_YT_HOSTS = new Set([
  "www.youtube.com",
  "youtube.com",
  "m.youtube.com",
  "youtu.be",
]);

const DEPTH_LABELS: Record<Depth, { label: string; cls: string }> = {
  1: {
    label: "Beginner",
    cls: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300",
  },
  2: {
    label: "Interview",
    cls: "bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300",
  },
  3: {
    label: "Deep",
    cls: "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300",
  },
};

const UNCOVERED_META: ReadonlyArray<{
  reason: UncoveredReason;
  badgeCls: string;
  hint: string;
}> = [
  {
    reason: "over budget",
    badgeCls: "bg-amber-50 text-amber-800 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-900/70",
    hint: "Skipped to stay within your time budget. Increase the budget or trim other topics.",
  },
  {
    reason: "below required depth",
    badgeCls: "bg-indigo-50 text-indigo-700 border-indigo-200 dark:bg-indigo-950/60 dark:text-indigo-300 dark:border-indigo-900/70",
    hint: "Videos were found, but none met your target depth. Try lowering the target level or renaming the topic.",
  },
  {
    reason: "no candidates found",
    badgeCls: "bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700",
    hint: "No captioned YouTube matches were found for this topic name. Try a broader or more standard search phrase.",
  },
];

function fmt(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const mm = String(m).padStart(h > 0 ? 2 : 1, "0");
  const ss = String(sec).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

function fmtClipDuration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const mins = Math.round(s / 60);
  if (mins >= 60) {
    const h = Math.floor(mins / 60);
    const rem = mins % 60;
    return rem > 0 ? `${h}h ${rem}m` : `${h}h`;
  }
  return mins >= 1 ? `${mins} min` : `${s}s`;
}

function fmtMinutes(min: number): string {
  const safeMin = Math.max(0, Math.round(min));
  const h = Math.floor(safeMin / 60);
  const rem = safeMin % 60;
  if (h === 0) return `${safeMin} min`;
  return rem > 0 ? `${h}h ${rem}m` : `${h}h`;
}

function isSafeYouTubeUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "https:" && ALLOWED_YT_HOSTS.has(parsed.hostname);
  } catch {
    return false;
  }
}

function isSafeThumbnailUrl(rawUrl: string): boolean {
  try {
    const parsed = new URL(rawUrl);
    return parsed.protocol === "https:" && parsed.hostname === "i.ytimg.com";
  } catch {
    return false;
  }
}

function buildMarkdown(title: string, result: ResultOut): string {
  const lines: string[] = [
    `# ${title}`,
    "",
    `- **Total watch time:** ${fmtMinutes(result.total_minutes)}`,
    `- **Topics covered:** ${result.coverage.covered} / ${result.coverage.total}`,
    `- **Segments:** ${result.items.length}`,
    "",
  ];

  if (result.items.length > 0) {
    lines.push("## Watch Plan", "");
    result.items.forEach((item, index) => {
      const startS = Math.max(0, item.start_s);
      const endS = Math.max(startS, item.end_s);
      const linkText = isSafeYouTubeUrl(item.url)
        ? `[${item.title}](${item.url})`
        : item.title;
      const topics = item.topics
        .map((t) => `${t.name} (${DEPTH_LABELS[t.depth].label})`)
        .join(", ");
      lines.push(
        `${index + 1}. ${linkText} — **${item.channel}** (${fmt(startS)}–${fmt(endS)})`,
      );
      if (item.reason) {
        lines.push(`   - Why: ${item.reason}`);
      }
      if (topics) {
        lines.push(`   - Covers: ${topics}`);
      }
    });
    lines.push("");
  }

  if (result.uncovered.length > 0) {
    lines.push("## Uncovered Topics", "");
    for (const u of result.uncovered) {
      lines.push(`- **${u.name}** (${u.module}) — ${u.reason}`);
    }
    lines.push("");
  }

  return lines.join("\n");
}

export default async function ResultPage({ params }: PageProps<"/plans/[id]">) {
  const { id } = await params;

  const [resultSettled, planSettled] = await Promise.allSettled([
    getResult(id),
    getPlan(id),
  ]);

  if (resultSettled.status === "rejected") {
    const err = resultSettled.reason;
    if (err instanceof ApiError && (err.status === 404 || err.status === 409)) {
      return (
        <div className="space-y-6">
          <StepIndicator current={3} />
          <div className={`${cardCls} space-y-4 p-6`}>
            <h1 className="text-xl font-bold text-slate-900 dark:text-slate-50">
              Result not ready yet
            </h1>
            <p className="text-sm leading-relaxed text-slate-600 dark:text-slate-400">
              This study plan does not have a completed watch plan yet. Review your topics and
              start a video search run.
            </p>
            <div className="flex flex-wrap gap-3">
              <Link href={`/plans/${id}/review`} className={btnCls}>
                Review topics
              </Link>
              <Link href="/" className={btn2Cls}>
                Start new plan
              </Link>
            </div>
          </div>
        </div>
      );
    }

    return (
      <div className="space-y-6">
        <StepIndicator current={3} />
        <ErrorBox
          title="Could not load watch plan"
          message={err instanceof Error ? err.message : "Failed to load result."}
        >
          <Link href={`/plans/${id}/review`} className={btn2Cls}>
            Back to review
          </Link>
          <Link href="/" className={btn2Cls}>
            Start new plan
          </Link>
        </ErrorBox>
      </div>
    );
  }

  const result = resultSettled.value;
  const plan: PlanOut | null = planSettled.status === "fulfilled" ? planSettled.value : null;
  const planTitle = plan?.title ?? "Your watch plan";

  const { items, uncovered, coverage, total_minutes } = result;
  const coveragePct =
    coverage.total > 0 ? Math.min(100, Math.round((coverage.covered / coverage.total) * 100)) : 0;

  const markdown = buildMarkdown(planTitle, result);

  const uncoveredByReason = UNCOVERED_META.map((meta) => ({
    ...meta,
    topics: uncovered.filter((u): u is UncoveredTopic => u.reason === meta.reason),
  })).filter((group) => group.topics.length > 0);

  return (
    <div className="space-y-6">
      <StepIndicator current={3} />

      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="space-y-1">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl dark:text-slate-50">
            {planTitle}
          </h1>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            Ordered watch plan in syllabus sequence.
          </p>
        </div>
        <ResultActions planId={id} markdown={markdown} />
      </div>

      <section aria-label="Watch plan summary" className="grid gap-3 sm:grid-cols-3">
        <div className={`${cardCls} p-4`}>
          <p className="text-xs font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Total Watch Time
          </p>
          <p className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50">
            {fmtMinutes(total_minutes)}
          </p>
        </div>

        <div className={`${cardCls} p-4`}>
          <div className="flex items-center justify-between gap-2">
            <p className="text-xs font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Topics Covered
            </p>
            <span className="text-xs font-semibold tabular-nums text-emerald-700 dark:text-emerald-400">
              {coveragePct}%
            </span>
          </div>
          <p className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50">
            {coverage.covered} / {coverage.total}
          </p>
          <div
            role="progressbar"
            aria-valuenow={coveragePct}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Topic coverage percentage"
            className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800"
          >
            <div
              className="h-full rounded-full bg-emerald-500"
              style={{ width: `${coveragePct}%` }}
            />
          </div>
        </div>

        <div className={`${cardCls} p-4`}>
          <p className="text-xs font-medium uppercase tracking-wider text-slate-500 dark:text-slate-400">
            Video Segments
          </p>
          <p className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-slate-50">
            {items.length}
          </p>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            {items.length === 1 ? "1 focused clip" : `${items.length} focused clips`}
          </p>
        </div>
      </section>

      {items.length === 0 ? (
        <section className={`${cardCls} space-y-4 p-8 text-center`}>
          <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-50">
            No matching video segments found
          </h2>
          <p className="mx-auto max-w-md text-sm text-slate-600 dark:text-slate-400">
            None of the candidate YouTube transcripts met the required depth and budget constraints
            for your {uncovered.length} topic{uncovered.length === 1 ? "" : "s"}.
          </p>
          <div className="flex flex-wrap items-center justify-center gap-3 pt-1">
            <Link href={`/plans/${id}/review`} className={btnCls}>
              Edit topics &amp; re-run
            </Link>
            <Link href="/" className={btn2Cls}>
              Try another level or budget
            </Link>
          </div>
        </section>
      ) : (
        <section aria-label="Recommended watch segments" className="space-y-3">
          <ol className="space-y-4">
            {items.map((item, idx) => {
              const startS = Math.max(0, item.start_s);
              const endS = Math.max(startS, item.end_s);
              const clipDuration = fmtClipDuration(endS - startS);
              const safeUrl = isSafeYouTubeUrl(item.url);
              const safeThumb = isSafeThumbnailUrl(item.thumbnail);

              return (
                <li
                  key={`${item.video_id}-${item.start_s}-${idx}`}
                  className={`${cardCls} flex flex-col gap-4 p-4 transition-shadow hover:shadow-sm sm:flex-row sm:p-5`}
                >
                  <div className="relative aspect-video w-full shrink-0 overflow-hidden rounded-lg bg-slate-100 sm:w-52 dark:bg-slate-800">
                    {safeThumb ? (
                      /* eslint-disable-next-line @next/next/no-img-element */
                      <img
                        src={item.thumbnail}
                        alt={`${item.title} video thumbnail`}
                        width={320}
                        height={180}
                        loading={idx < 3 ? "eager" : "lazy"}
                        className="h-full w-full object-cover"
                      />
                    ) : (
                      <div className="flex h-full w-full items-center justify-center text-xs text-slate-400">
                        No thumbnail
                      </div>
                    )}
                    <span className="absolute top-2 left-2 inline-flex h-6 min-w-6 items-center justify-center rounded-md bg-slate-900/85 px-1.5 text-xs font-bold text-white backdrop-blur-xs">
                      {idx + 1}
                    </span>
                  </div>

                  <div className="min-w-0 flex-1 space-y-2.5">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0 flex-1 space-y-1">
                        {safeUrl ? (
                          <a
                            href={item.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-baseline gap-1.5 text-base font-semibold leading-snug text-slate-900 underline decoration-slate-300 underline-offset-3 transition-colors hover:text-indigo-600 hover:decoration-indigo-500 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 dark:text-slate-50 dark:decoration-slate-700 dark:hover:text-indigo-400"
                          >
                            <span>{item.title}</span>
                            <span aria-hidden="true" className="text-xs text-slate-400">
                              ↗
                            </span>
                          </a>
                        ) : (
                          <span className="text-base font-semibold leading-snug text-slate-900 dark:text-slate-50">
                            {item.title}
                          </span>
                        )}
                        <p className="text-xs font-medium text-slate-500 dark:text-slate-400">
                          {item.channel}
                        </p>
                      </div>

                      <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-xs font-semibold tabular-nums text-indigo-700 dark:border-indigo-900/70 dark:bg-indigo-950/60 dark:text-indigo-300">
                        <span>
                          {fmt(startS)} – {fmt(endS)}
                        </span>
                        <span className="text-indigo-400 dark:text-indigo-500">·</span>
                        <span>{clipDuration}</span>
                      </span>
                    </div>

                    {item.reason && (
                      <p className="text-sm leading-relaxed text-slate-700 dark:text-slate-300">
                        {item.reason}
                      </p>
                    )}

                    {item.topics.length > 0 && (
                      <ul className="flex flex-wrap gap-1.5 pt-0.5" aria-label="Topics covered">
                        {item.topics.map((topic) => {
                          const depthMeta = DEPTH_LABELS[topic.depth];
                          return (
                            <li
                              key={topic.topic_id}
                              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${depthMeta.cls}`}
                            >
                              <span>{topic.name}</span>
                              <span className="opacity-70">· {depthMeta.label}</span>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
        </section>
      )}

      {uncoveredByReason.length > 0 && (
        <section aria-labelledby="uncovered-heading" className={`${cardCls} space-y-4 p-5 sm:p-6`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2
              id="uncovered-heading"
              className="text-lg font-semibold text-slate-900 dark:text-slate-50"
            >
              Uncovered topics ({uncovered.length})
            </h2>
            <Link
              href={`/plans/${id}/review`}
              className="text-xs font-medium text-indigo-600 hover:underline dark:text-indigo-400"
            >
              Adjust topics →
            </Link>
          </div>

          <div className="space-y-4">
            {uncoveredByReason.map((group) => (
              <div
                key={group.reason}
                className="space-y-2 rounded-xl border border-slate-100 bg-slate-50/70 p-4 dark:border-slate-800 dark:bg-slate-950/40"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${group.badgeCls}`}
                  >
                    {group.reason}
                  </span>
                  <span className="text-xs text-slate-500 dark:text-slate-400">{group.hint}</span>
                </div>
                <ul className="space-y-1.5 pt-1 text-sm">
                  {group.topics.map((u) => (
                    <li
                      key={u.topic_id}
                      className="flex flex-wrap items-baseline justify-between gap-2 text-slate-800 dark:text-slate-200"
                    >
                      <span className="font-medium">{u.name}</span>
                      <span className="text-xs text-slate-500 dark:text-slate-400">{u.module}</span>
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
