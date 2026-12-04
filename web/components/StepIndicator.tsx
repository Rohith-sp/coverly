import Link from "next/link";

const STEPS = [
  { num: 1, label: "Plan" },
  { num: 2, label: "Review" },
  { num: 3, label: "Results" },
] as const;

type StepNum = 1 | 2 | 3;

function hrefFor(num: StepNum, planId?: string): string | null {
  if (num === 1) return "/new";
  if (num === 2 && planId) return `/plans/${planId}/review`;
  return null;
}

export function StepIndicator({
  current,
  planId,
  running = false,
}: {
  current: StepNum;
  planId?: string;
  /** Step 3 is in progress (job running) rather than finished. */
  running?: boolean;
}) {
  return (
    <nav aria-label="Progress" className="no-print">
      <ol className="flex items-center">
        {STEPS.map((step, idx) => {
          const isDone = step.num < current;
          const isCurrent = step.num === current;
          const href = isDone ? hrefFor(step.num, planId) : null;
          const body = (
            <>
              <span
                className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border text-xs font-semibold tabular-nums transition-colors ${
                  isCurrent
                    ? "border-accent bg-accent text-accent-ink"
                    : isDone
                      ? "border-ok-line bg-ok-soft text-ok"
                      : "border-line-strong bg-surface text-ink-3"
                }`}
              >
                {isDone ? (
                  <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="h-3.5 w-3.5">
                    <path
                      fillRule="evenodd"
                      d="M16.7 5.3a1 1 0 0 1 0 1.4l-7.5 7.5a1 1 0 0 1-1.4 0L3.3 9.7a1 1 0 1 1 1.4-1.4l3.8 3.8 6.8-6.8a1 1 0 0 1 1.4 0Z"
                      clipRule="evenodd"
                    />
                  </svg>
                ) : (
                  step.num
                )}
              </span>
              <span
                className={`text-sm font-medium ${isCurrent ? "text-ink" : isDone ? "text-ink-2" : "text-ink-3"}`}
              >
                {step.label}
                {isCurrent && running && <span className="sr-only"> (in progress)</span>}
              </span>
            </>
          );
          return (
            <li key={step.num} className="flex items-center">
              {href ? (
                <Link
                  href={href}
                  className="flex items-center gap-2 rounded-lg hover:[&>span:last-child]:text-ink"
                >
                  {body}
                </Link>
              ) : (
                <div aria-current={isCurrent ? "step" : undefined} className="flex items-center gap-2">
                  {body}
                </div>
              )}
              {idx < STEPS.length - 1 && (
                <span
                  aria-hidden="true"
                  className={`mx-3 h-px w-8 sm:mx-4 sm:w-14 ${step.num < current ? "bg-ok-line" : "bg-line-strong"}`}
                />
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
