/** Accessible horizontal progress bar on the design tokens. */
export function Meter({
  value,
  max,
  label,
  tone = "accent",
  className = "",
}: {
  value: number;
  max: number;
  label: string;
  tone?: "accent" | "ok" | "bad";
  className?: string;
}) {
  const safeMax = Math.max(0, max);
  const now = Math.max(0, Math.min(value, safeMax));
  const width = safeMax > 0 ? (now / safeMax) * 100 : 0;
  const fill = tone === "ok" ? "bg-ok" : tone === "bad" ? "bg-bad" : "bg-accent";
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={safeMax}
      aria-valuenow={Math.round(now)}
      className={`h-2 w-full overflow-hidden rounded-full bg-surface-2 ${className}`}
    >
      <div
        className={`h-full rounded-full ${fill} transition-[width] duration-300`}
        style={{ width: `${width}%` }}
      />
    </div>
  );
}
