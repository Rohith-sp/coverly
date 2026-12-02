const STEPS = [
  { num: 1, label: "Paste Syllabus" },
  { num: 2, label: "Review Topics" },
  { num: 3, label: "Get Watch Plan" },
] as const;

export function StepIndicator({ current }: { current: 1 | 2 | 3 }) {
  return (
    <nav aria-label="Plan progress" className="mb-6">
      <ol className="flex flex-wrap items-center gap-2 text-xs font-medium sm:gap-3 sm:text-sm">
        {STEPS.map((step, idx) => {
          const isDone = step.num < current;
          const isCurrent = step.num === current;
          return (
            <li key={step.num} className="flex items-center gap-2 sm:gap-3">
              <div
                aria-current={isCurrent ? "step" : undefined}
                className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 transition-colors ${
                  isCurrent
                    ? "border-indigo-600 bg-indigo-50 text-indigo-700 dark:border-indigo-500 dark:bg-indigo-950/60 dark:text-indigo-300"
                    : isDone
                      ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300"
                      : "border-slate-200 bg-white text-slate-500 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400"
                }`}
              >
                <span
                  className={`flex h-4 w-4 items-center justify-center rounded-full text-[11px] font-semibold ${
                    isCurrent
                      ? "bg-indigo-600 text-white"
                      : isDone
                        ? "bg-emerald-600 text-white"
                        : "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                  }`}
                >
                  {isDone ? "✓" : step.num}
                </span>
                <span>{step.label}</span>
              </div>
              {idx < STEPS.length - 1 && (
                <span aria-hidden="true" className="text-slate-300 dark:text-slate-700">
                  →
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
