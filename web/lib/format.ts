import type { Depth, ResultItem, ResultOut } from "./api";

export const DEPTH_NAMES: Record<Depth, string> = { 1: "Beginner", 2: "Interview", 3: "Deep" };

const ALLOWED_YT_HOSTS = new Set(["www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"]);

/** m:ss or h:mm:ss */
export function fmtClock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const mm = String(m).padStart(h > 0 ? 2 : 1, "0");
  const ss = String(sec).padStart(2, "0");
  return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

export function fmtMinutes(min: number): string {
  const safe = Math.max(0, Math.round(min));
  const h = Math.floor(safe / 60);
  const rem = safe % 60;
  if (h === 0) return `${safe} min`;
  return rem > 0 ? `${h}h ${rem}m` : `${h}h`;
}

export function fmtClipDuration(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds));
  const mins = Math.round(s / 60);
  if (mins >= 1) return fmtMinutes(mins);
  return `${s}s`;
}

export function isSafeYouTubeUrl(raw: string): boolean {
  try {
    const u = new URL(raw);
    return u.protocol === "https:" && ALLOWED_YT_HOSTS.has(u.hostname);
  } catch {
    return false;
  }
}

export function isSafeThumbnailUrl(raw: string): boolean {
  try {
    const u = new URL(raw);
    return u.protocol === "https:" && u.hostname === "i.ytimg.com";
  } catch {
    return false;
  }
}

/** Deep link that opens the video at the start of the range. Returns null for unsafe URLs. */
export function startLink(item: ResultItem): string | null {
  if (!isSafeYouTubeUrl(item.url)) return null;
  try {
    const u = new URL(item.url);
    u.searchParams.set("t", `${Math.max(0, Math.floor(item.start_s))}s`);
    return u.toString();
  } catch {
    return null;
  }
}

export function buildMarkdown(title: string, result: ResultOut, budgetHours: number | null): string {
  const lines: string[] = [
    `# ${title}`,
    "",
    `- **Total watch time:** ${fmtMinutes(result.total_minutes)}${
      budgetHours !== null ? ` (budget ${budgetHours}h)` : ""
    }`,
    `- **Topics covered:** ${result.coverage.covered} / ${result.coverage.total}`,
    `- **Segments:** ${result.items.length}`,
    "",
  ];

  if (result.items.length > 0) {
    lines.push("## Watch plan", "");
    result.items.forEach((item, i) => {
      const start = Math.max(0, item.start_s);
      const end = Math.max(start, item.end_s);
      const link = startLink(item);
      const name = link ? `[${item.title}](${link})` : item.title;
      lines.push(`${i + 1}. ${name} by **${item.channel}**, ${fmtClock(start)} to ${fmtClock(end)}`);
      if (item.reason) lines.push(`   - Why: ${item.reason}`);
      const topics = item.topics.map((t) => `${t.name} (${DEPTH_NAMES[t.depth]})`).join(", ");
      if (topics) lines.push(`   - Covers: ${topics}`);
    });
    lines.push("");
  }

  if (result.uncovered.length > 0) {
    lines.push("## Uncovered topics", "");
    for (const u of result.uncovered) lines.push(`- **${u.name}** (${u.module}): ${u.reason}`);
    lines.push("");
  }
  return lines.join("\n");
}
