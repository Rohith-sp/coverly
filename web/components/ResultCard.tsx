import type { ReactNode } from "react";
import type { Depth, ProgressStatus, ResultItem } from "@/lib/api";
import {
  DEPTH_NAMES,
  fmtClipDuration,
  fmtClock,
  isSafeThumbnailUrl,
  startLink,
} from "@/lib/format";
import { cardCls } from "@/components/ui";

const DEPTH_CLS: Record<Depth, string> = {
  1: "border-line bg-surface-2 text-ink-2",
  2: "border-info-line bg-info-soft text-info",
  3: "border-ok-line bg-ok-soft text-ok",
};

function Pips({ depth }: { depth: Depth }) {
  return (
    <span aria-hidden="true" className="flex gap-0.5">
      {[1, 2, 3].map((n) => (
        <span key={n} className={`h-1.5 w-1.5 rounded-full ${n <= depth ? "bg-current" : "bg-current opacity-25"}`} />
      ))}
    </span>
  );
}

const STATUS_BADGE: Record<Exclude<ProgressStatus, "todo">, { label: string; cls: string }> = {
  done: { label: "Done", cls: "border-ok-line bg-ok-soft text-ok" },
  skipped: { label: "Skipped", cls: "border-line-strong bg-surface-2 text-ink-3" },
};

export function ResultCard({
  item,
  index,
  status = "todo",
  controls,
}: {
  item: ResultItem;
  index: number;
  status?: ProgressStatus;
  /** Interactive progress controls (rendered above the card-wide link). */
  controls?: ReactNode;
}) {
  const start = Math.max(0, item.start_s);
  const end = Math.max(start, item.end_s);
  const link = startLink(item);
  const thumb = isSafeThumbnailUrl(item.thumbnail);

  const titleEl = link ? (
    <a
      href={link}
      target="_blank"
      rel="noopener noreferrer"
      className="text-[15px] font-semibold leading-snug text-ink transition-colors after:absolute after:inset-0 after:content-[''] hover:text-accent sm:text-base"
    >
      {item.title}
      <span className="sr-only"> (opens YouTube in a new tab)</span>
    </a>
  ) : (
    <span className="text-[15px] font-semibold leading-snug text-ink sm:text-base">{item.title}</span>
  );

  return (
    <li
      id={`item-${index + 1}`}
      className={`${cardCls} group relative flex scroll-mt-24 flex-col gap-4 p-4 transition-[border-color,box-shadow,opacity] hover:border-accent-line hover:shadow-pop sm:flex-row sm:p-5 ${
        status === "todo" ? "" : "opacity-75"
      }`}
    >
      <div className="relative aspect-video w-full shrink-0 overflow-hidden rounded-xl bg-surface-2 sm:w-56">
        {thumb ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img
            src={item.thumbnail}
            alt=""
            width={320}
            height={180}
            loading={index < 2 ? "eager" : "lazy"}
            decoding="async"
            referrerPolicy="no-referrer"
            className="h-full w-full object-cover transition-transform duration-500 group-hover:scale-[1.03]"
          />
        ) : (
          <div className="flex h-full w-full items-center justify-center text-xs text-ink-3">
            No thumbnail
          </div>
        )}
        <span className="absolute top-2 left-2 flex h-6 min-w-6 items-center justify-center rounded-md bg-ink/85 px-1.5 text-xs font-bold text-bg backdrop-blur-xs">
          {index + 1}
        </span>
        <span className="absolute right-2 bottom-2 rounded-md bg-ink/85 px-1.5 py-0.5 text-[11px] font-semibold tabular-nums text-bg">
          {fmtClipDuration(end - start)}
        </span>
      </div>

      <div className="min-w-0 flex-1 space-y-3">
        <div className="space-y-1">
          <div className="flex items-start justify-between gap-3">
            {titleEl}
            {status !== "todo" && (
              <span
                className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${STATUS_BADGE[status].cls}`}
              >
                {STATUS_BADGE[status].label}
              </span>
            )}
          </div>
          <p className="text-xs font-medium text-ink-3">{item.channel}</p>
        </div>

        <div className="relative z-10 flex flex-wrap items-center gap-2">
          {link ? (
            <a
              href={link}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1.5 rounded-full border border-accent-line bg-accent-soft px-3 py-1 text-xs font-semibold tabular-nums text-accent hover:bg-accent hover:text-accent-ink"
            >
              <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="h-3 w-3">
                <path d="M6.3 3.84A1.5 1.5 0 0 0 4 5.11v9.78a1.5 1.5 0 0 0 2.3 1.27l7.72-4.89a1.5 1.5 0 0 0 0-2.54L6.3 3.84Z" />
              </svg>
              {fmtClock(start)} to {fmtClock(end)}
            </a>
          ) : (
            <span className="rounded-full border border-line bg-surface-2 px-3 py-1 text-xs font-semibold tabular-nums text-ink-2">
              {fmtClock(start)} to {fmtClock(end)}
            </span>
          )}
        </div>

        {item.reason && <p className="text-sm leading-relaxed text-ink-2">{item.reason}</p>}

        {item.topics.length > 0 && (
          <ul className="flex flex-wrap gap-1.5" aria-label="Topics covered in this range">
            {item.topics.map((t) => (
              <li
                key={t.topic_id}
                title={`Covered at ${DEPTH_NAMES[t.depth]} depth`}
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${DEPTH_CLS[t.depth]}`}
              >
                <Pips depth={t.depth} />
                {t.name}
                <span className="sr-only">, {DEPTH_NAMES[t.depth]} depth</span>
              </li>
            ))}
          </ul>
        )}

        {controls && <div className="relative z-10">{controls}</div>}
      </div>
    </li>
  );
}
