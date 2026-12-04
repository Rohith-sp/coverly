// Client-side mirrors of api/study.py for optimistic progress updates, plus date helpers.
import { itemKey, type ItemProgress, type ProgressSummary, type ResultItem } from "./api";
import { startLink } from "./format";

export const DEFAULT_RATIO = 1.4;
export const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const;

export type ProgressMap = Record<string, ItemProgress>;

const rangeSeconds = (i: ResultItem) => Math.max(0, i.end_s - i.start_s);

export function remainingSeconds(item: ResultItem, p: ItemProgress | undefined): number {
  if (p && p.status !== "todo") return 0;
  return Math.max(0, rangeSeconds(item) - (p?.position_s ?? 0));
}

export function realisticMinutes(videoMinutes: number, ratio: number): number {
  if (videoMinutes <= 0) return 0;
  return Math.max(1, Math.ceil(videoMinutes * ratio - 1e-9));
}

export function summarize(items: ResultItem[], progress: ProgressMap, ratio: number): ProgressSummary {
  const planned = items.reduce((s, i) => s + rangeSeconds(i), 0);
  const remaining = items.reduce((s, i) => s + remainingSeconds(i, progress[itemKey(i)]), 0);
  const count = (st: string) => items.filter((i) => progress[itemKey(i)]?.status === st).length;
  return {
    items_total: items.length,
    items_done: count("done"),
    items_skipped: count("skipped"),
    planned_minutes: Math.round(planned / 60),
    remaining_minutes: Math.round(remaining / 60),
    realistic_total_minutes: realisticMinutes(planned / 60, ratio),
    realistic_remaining_minutes: realisticMinutes(remaining / 60, ratio),
  };
}

/** Deep link at the resume point of an item (range start plus any saved position). */
export function resumeLink(item: ResultItem, p: ItemProgress | undefined): string | null {
  return startLink({ ...item, start_s: item.start_s + (p?.position_s ?? 0) });
}

/** "YYYY-MM-DD" as a local Date (no UTC shift). */
export function parseDay(iso: string): Date {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, (m ?? 1) - 1, d ?? 1);
}

export function isoDay(d: Date): string {
  const m = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${d.getFullYear()}-${m}-${day}`;
}

export function mondayOf(iso: string): string {
  const d = parseDay(iso);
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return isoDay(d);
}

export function fmtDay(iso: string, opts: Intl.DateTimeFormatOptions = {}): string {
  return new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric", ...opts }).format(
    parseDay(iso),
  );
}

export function pct(part: number, whole: number): number {
  return whole > 0 ? Math.min(100, Math.round((part / whole) * 100)) : 0;
}
