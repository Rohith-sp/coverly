export function Loading({ label = "Loading..." }: { label?: string }) {
  return (
    <div role="status" className="flex items-center gap-2.5 py-6 text-sm text-ink-2">
      <span
        aria-hidden="true"
        className="h-4 w-4 animate-spin rounded-full border-2 border-line-strong border-t-accent"
      />
      <span>{label}</span>
    </div>
  );
}

/** Generic page-shaped skeleton used by route loading.tsx files (prevents layout shift). */
export function PageSkeleton({ rows = 3 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="space-y-6">
      <div className="space-y-3">
        <div className="skeleton h-9 w-2/3" />
        <div className="skeleton h-4 w-1/2" />
      </div>
      <div className="space-y-4">
        {Array.from({ length: rows }, (_, i) => (
          <div key={i} className="skeleton h-28 w-full rounded-2xl" />
        ))}
      </div>
      <span className="sr-only">Loading...</span>
    </div>
  );
}
