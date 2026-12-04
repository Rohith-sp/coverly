import type { ReactNode } from "react";

export function ErrorBox({
  title,
  message,
  tone = "error",
  children,
}: {
  title?: string;
  message: string;
  tone?: "error" | "warn";
  children?: ReactNode;
}) {
  const warn = tone === "warn";
  return (
    <div
      role={warn ? "status" : "alert"}
      className={`flex items-start gap-3 rounded-2xl border p-4 text-sm ${
        warn
          ? "border-warn-line bg-warn-soft text-ink"
          : "border-bad-line bg-bad-soft text-ink"
      }`}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 20 20"
        fill="currentColor"
        className={`mt-0.5 h-5 w-5 shrink-0 ${warn ? "text-warn" : "text-bad"}`}
      >
        <path
          fillRule="evenodd"
          d="M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0Zm-8-5a.75.75 0 0 1 .75.75v4.5a.75.75 0 0 1-1.5 0v-4.5A.75.75 0 0 1 10 5Zm0 10a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z"
          clipRule="evenodd"
        />
      </svg>
      <div className="min-w-0 flex-1 space-y-2">
        {title && <p className="font-semibold">{title}</p>}
        <p className="leading-relaxed text-ink-2">{message}</p>
        {children && <div className="flex flex-wrap items-center gap-2.5 pt-1">{children}</div>}
      </div>
    </div>
  );
}
