export function Loading({ label = "Loading..." }: { label?: string }) {
  return (
    <div
      role="status"
      className="flex items-center gap-2.5 py-6 text-sm text-slate-600 dark:text-slate-400"
    >
      <span
        aria-hidden="true"
        className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-indigo-600 dark:border-slate-700 dark:border-t-indigo-400"
      />
      <span>{label}</span>
    </div>
  );
}
