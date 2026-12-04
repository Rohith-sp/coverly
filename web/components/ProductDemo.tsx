"use client";

import { useEffect, useRef, useState } from "react";

/* Illustrative, token-driven product demo. Every frame is a pure function of time `t` (ms),
   rendered on a fixed 960x600 canvas that is scaled to fit. No media files. */

const W = 960;
const H = 600;
const CHROME = 40;
const LOOP = 18000;
const FINAL_T = 15800; // static frame: result done, "Copied" showing
const SYLLABUS =
  "Data structures for interviews: arrays, hashing, two pointers, binary search, trees, graphs, DP";
const RENAMED = "Hash tables and sets";

const SCENES = [
  { start: 0, end: 4500, url: "coverly.app/new" },
  { start: 4500, end: 8800, url: "coverly.app/plans/…/review" },
  { start: 8800, end: 12000, url: "coverly.app/plans/…/run" },
  { start: 12000, end: LOOP, url: "coverly.app/plans/…" },
] as const;

const clamp = (n: number, a = 0, b = 1) => Math.min(b, Math.max(a, n));
const prog = (t: number, start: number, dur: number) => clamp((t - start) / dur);
const easeOut = (x: number) => 1 - Math.pow(1 - x, 3);
const easeInOut = (x: number) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);

const CURSOR_KF: ReadonlyArray<readonly [number, number, number]> = [
  [0, 820, 210],
  [2700, 560, 230],
  [3100, 293, 336],
  [3700, 293, 336],
  [4100, 220, 422],
  [5600, 220, 422],
  [6000, 400, 169],
  [7400, 400, 169],
  [8100, 210, 492],
  [14000, 210, 492],
  [14300, 830, 300],
  [14900, 780, 60],
  [LOOP, 780, 60],
];
const CLICKS = [3200, 4050, 6050, 8250, 15100] as const;

function cursorAt(t: number) {
  for (let i = 0; i < CURSOR_KF.length - 1; i++) {
    const [t0, x0, y0] = CURSOR_KF[i];
    const [t1, x1, y1] = CURSOR_KF[i + 1];
    if (t >= t0 && t <= t1) {
      const k = easeInOut(prog(t, t0, t1 - t0));
      return { x: x0 + (x1 - x0) * k, y: y0 + (y1 - y0) * k };
    }
  }
  const last = CURSOR_KF[CURSOR_KF.length - 1];
  return { x: last[1], y: last[2] };
}

const MODULES = [
  { name: "Arrays and hashing", topics: ["Arrays", "Hash maps"] },
  { name: "Search patterns", topics: ["Two pointers", "Binary search"] },
  { name: "Trees, graphs and DP", topics: ["Trees", "Graphs", "Dynamic programming"] },
] as const;

const STAGES = ["Searching YouTube", "Fetching transcripts", "Tagging segments", "Optimizing the set"] as const;

const CARDS = [
  { title: "Arrays and hashing walkthrough", range: "02:10 to 18:45", topics: ["Arrays", "Hash tables"] },
  { title: "Two pointers and sliding window", range: "05:30 to 14:20", topics: ["Two pointers"] },
  { title: "Binary search, step by step", range: "14:20 to 26:00", topics: ["Binary search"] },
  { title: "Trees and graph traversal", range: "03:00 to 31:15", topics: ["Trees", "Graphs"] },
] as const;

function Pill({ children, mono }: { children: React.ReactNode; mono?: boolean }) {
  return (
    <span
      className={`inline-flex items-center rounded-full border border-line bg-surface-2 px-2.5 py-0.5 text-xs font-medium text-ink-2 ${
        mono ? "font-mono tabular-nums" : ""
      }`}
    >
      {children}
    </span>
  );
}

function SceneNew({ t }: { t: number }) {
  const n = Math.floor(clamp((t - 400) / 22, 0, 1) * SYLLABUS.length);
  const typing = t >= 400 && n < SYLLABUS.length;
  const picked = t >= 3250;
  const pressed = t >= 4000 && t < 4250;
  const levels = ["Beginner", "Interview", "Deep"];
  return (
    <>
      <p className="absolute left-[120px] top-[34px] font-display text-[26px] font-semibold tracking-tight text-ink">
        What do you want to learn?
      </p>
      <div
        className="absolute left-[120px] top-[90px] h-[190px] w-[720px] rounded-xl border bg-surface px-3.5 py-3 text-[15px] leading-relaxed text-ink"
        style={{ borderColor: typing || n === 0 ? "var(--accent)" : "var(--line-strong)" }}
      >
        {SYLLABUS.slice(0, n)}
        {t < 3000 && (
          <span
            className="ml-px inline-block h-[17px] w-[2px] translate-y-[3px] bg-accent"
            style={{ opacity: typing || Math.floor(t / 450) % 2 === 0 ? 1 : 0 }}
          />
        )}
      </div>
      <p className="absolute left-[120px] top-[296px] text-xs font-semibold uppercase tracking-[0.12em] text-ink-3">
        Level
      </p>
      {levels.map((l, i) => {
        const on = picked ? i === 1 : i === 0;
        return (
          <div
            key={l}
            className="absolute top-[316px] flex h-10 w-[110px] items-center justify-center rounded-xl border text-sm font-medium"
            style={{
              left: 120 + i * 118,
              background: on ? "var(--accent-soft)" : "var(--surface)",
              borderColor: on ? "var(--accent)" : "var(--line-strong)",
              color: on ? "var(--accent)" : "var(--ink-2)",
            }}
          >
            {l}
          </div>
        );
      })}
      <div
        className="absolute left-[120px] top-[400px] flex h-11 w-[200px] items-center justify-center rounded-xl bg-accent text-sm font-semibold text-accent-ink shadow-card"
        style={{ transform: pressed ? "translateY(1px) scale(0.98)" : undefined }}
      >
        Build my watch list
      </div>
    </>
  );
}

function SceneReview({ t }: { t: number }) {
  const rel = t - 4500;
  let row = 0;
  const editing = t >= 6050 && t < 7400;
  const renamed = t >= 7100;
  const typed = Math.floor(clamp((t - 6300) / 40, 0, RENAMED.length));
  return (
    <>
      <p className="absolute left-[120px] top-[30px] font-display text-[26px] font-semibold tracking-tight text-ink">
        Review your topics
      </p>
      <div className="absolute left-[120px] top-[80px] w-[720px] space-y-2 rounded-2xl border border-line bg-surface p-3 shadow-card">
        {MODULES.map((m) => {
          const mi = row++;
          return (
            <div key={m.name}>
              <div
                className="flex h-8 items-center text-sm font-semibold text-ink"
                style={{ opacity: easeOut(prog(rel, 250 + mi * 90, 300)), transform: `translateY(${(1 - easeOut(prog(rel, 250 + mi * 90, 300))) * 8}px)` }}
              >
                {m.name}
              </div>
              {m.topics.map((tp) => {
                const idx = row++;
                const a = easeOut(prog(rel, 250 + idx * 90, 300));
                const isRen = tp === "Hash maps";
                const label = isRen ? (renamed ? RENAMED : editing && t >= 6300 ? RENAMED.slice(0, typed) : tp) : tp;
                return (
                  <div
                    key={tp}
                    className="ml-4 flex h-[30px] items-center gap-2 text-sm text-ink-2"
                    style={{ opacity: a, transform: `translateY(${(1 - a) * 8}px)` }}
                  >
                    <span className="h-1.5 w-1.5 rounded-full bg-ink-3" />
                    <span
                      className="rounded-md px-2 py-0.5"
                      style={{
                        border: `1px solid ${isRen && editing ? "var(--accent)" : "transparent"}`,
                        background: isRen && editing ? "var(--surface)" : undefined,
                        color: isRen && renamed ? "var(--ink)" : undefined,
                      }}
                    >
                      {label}
                      {isRen && editing && t < 7100 && (
                        <span className="ml-px inline-block h-[14px] w-[2px] translate-y-[2px] bg-accent" />
                      )}
                    </span>
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
      <div
        className="absolute left-[120px] top-[470px] flex h-11 w-[180px] items-center justify-center rounded-xl bg-accent text-sm font-semibold text-accent-ink shadow-card"
        style={{ transform: t >= 8200 && t < 8450 ? "translateY(1px) scale(0.98)" : undefined }}
      >
        Find videos
      </div>
    </>
  );
}

function SceneRun({ t }: { t: number }) {
  const p = prog(t, 8900, 2600);
  const stage = Math.min(3, Math.floor(p * 4));
  return (
    <div className="absolute left-1/2 top-[110px] w-[480px] -translate-x-1/2 rounded-2xl border border-line bg-surface p-7 shadow-card">
      <p className="font-display text-xl font-semibold text-ink">Building your watch list</p>
      <ul className="mt-5 space-y-2.5">
        {STAGES.map((s, i) => {
          const done = i < stage || p >= 1;
          const active = i === stage && p < 1;
          return (
            <li key={s} className="flex items-center gap-3 text-sm" style={{ color: done || active ? "var(--ink)" : "var(--ink-3)" }}>
              <span
                className="flex h-5 w-5 items-center justify-center rounded-full border text-[11px]"
                style={{
                  borderColor: done ? "var(--ok)" : active ? "var(--accent)" : "var(--line-strong)",
                  background: done ? "var(--ok-soft)" : undefined,
                  color: done ? "var(--ok)" : "var(--accent)",
                }}
              >
                {done ? "✓" : active ? "…" : ""}
              </span>
              {s}
            </li>
          );
        })}
      </ul>
      <div className="mt-6 h-2 w-full overflow-hidden rounded-full bg-surface-2">
        <div className="h-full rounded-full bg-accent" style={{ width: `${p * 100}%` }} />
      </div>
      <p className="mt-2 text-right text-xs tabular-nums text-ink-3">{Math.round(p * 100)}%</p>
    </div>
  );
}

function SceneResult({ t }: { t: number }) {
  const r = 26;
  const c = 2 * Math.PI * r;
  const ring = easeOut(prog(t, 12300, 1300));
  const copied = t >= 15100 && t < 17100;
  return (
    <>
      <div className="absolute left-[60px] top-[28px] flex items-center gap-4">
        <div className="relative h-16 w-16">
          <svg viewBox="0 0 64 64" className="h-16 w-16 -rotate-90">
            <circle cx="32" cy="32" r={r} fill="none" strokeWidth="6" stroke="var(--line-strong)" />
            <circle cx="32" cy="32" r={r} fill="none" strokeWidth="6" strokeLinecap="round" stroke="var(--ok)" strokeDasharray={c} strokeDashoffset={c * (1 - ring)} />
          </svg>
          <span className="absolute inset-0 flex items-center justify-center text-sm font-semibold tabular-nums text-ink">
            {Math.round(ring * 100)}%
          </span>
        </div>
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.12em] text-ink-3">Your watch list</p>
          <p className="font-display text-xl font-semibold text-ink">Interview prep (sample)</p>
        </div>
      </div>
      <div
        className="absolute left-[700px] top-[40px] flex h-10 w-[160px] items-center justify-center rounded-xl border text-sm font-medium"
        style={{
          borderColor: copied ? "var(--ok-line)" : "var(--line-strong)",
          background: copied ? "var(--ok-soft)" : "var(--surface)",
          color: copied ? "var(--ok)" : "var(--ink)",
        }}
      >
        {copied ? "Copied" : "Copy as Markdown"}
      </div>
      {CARDS.map((cd, i) => {
        const a = easeOut(prog(t, 12900 + i * 350, 500));
        return (
          <div
            key={cd.title}
            className="absolute left-[60px] flex h-[84px] w-[840px] items-center gap-4 rounded-2xl border border-line bg-surface px-4 shadow-card"
            style={{ top: 120 + i * 92, opacity: a, transform: `translateX(${(1 - a) * 40}px)` }}
          >
            <div className="flex h-[56px] w-[100px] shrink-0 items-center justify-center rounded-lg bg-accent-soft text-accent">
              <svg viewBox="0 0 20 20" className="h-5 w-5" fill="currentColor">
                <path d="M7 5.5v9l7-4.5-7-4.5Z" />
              </svg>
            </div>
            <div className="min-w-0 flex-1">
              <p className="truncate text-[15px] font-semibold text-ink">{cd.title}</p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                <Pill mono>{cd.range}</Pill>
                {cd.topics.map((tp) => (
                  <span key={tp} className="inline-flex items-center rounded-full border border-ok-line bg-ok-soft px-2.5 py-0.5 text-xs font-medium text-ok">
                    {tp}
                  </span>
                ))}
              </div>
            </div>
          </div>
        );
      })}
    </>
  );
}

function Cursor({ t }: { t: number }) {
  const { x, y } = cursorAt(t);
  const vis = t > 300 && t < 8800 ? 1 : t >= 14000 && t < 17000 ? 1 : 0;
  const down = CLICKS.some((c) => Math.abs(t - c) < 140);
  return (
    <svg
      viewBox="0 0 24 24"
      className="pointer-events-none absolute left-0 top-0 h-6 w-6 drop-shadow"
      style={{
        transform: `translate(${x}px, ${y}px) scale(${down ? 0.82 : 1})`,
        transformOrigin: "3px 2px",
        opacity: vis,
        transition: "opacity 200ms",
        zIndex: 20,
      }}
    >
      <path d="M4 2.5v17l4.6-4.2 3 6.4 2.7-1.2-3-6.3H18L4 2.5Z" fill="#fff" stroke="#1b1a17" strokeWidth="1.4" strokeLinejoin="round" />
    </svg>
  );
}

function usePrefersReduced() {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const read = () => setReduced(mq.matches || document.documentElement.dataset.motion === "reduce");
    read();
    mq.addEventListener("change", read);
    const mo = new MutationObserver(read);
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-motion"] });
    return () => {
      mq.removeEventListener("change", read);
      mo.disconnect();
    };
  }, []);
  return reduced;
}

export function ProductDemo() {
  const wrapRef = useRef<HTMLDivElement>(null);
  const [scale, setScale] = useState(0);
  const [tState, setT] = useState(FINAL_T);
  const [inView, setInView] = useState(false);
  const [tabVisible, setTabVisible] = useState(true);
  const [userPaused, setUserPaused] = useState(false);
  const reduced = usePrefersReduced();
  const t = reduced ? FINAL_T : tState;
  const tRef = useRef(0);
  const started = useRef(false);

  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setScale(el.clientWidth / W));
    ro.observe(el);
    setScale(el.clientWidth / W);
    const io = new IntersectionObserver(([e]) => setInView(e.isIntersecting), { threshold: 0.25 });
    io.observe(el);
    const vis = () => setTabVisible(!document.hidden);
    vis();
    document.addEventListener("visibilitychange", vis);
    return () => {
      ro.disconnect();
      io.disconnect();
      document.removeEventListener("visibilitychange", vis);
    };
  }, []);

  const running = inView && tabVisible && !userPaused && !reduced;

  useEffect(() => {
    if (reduced) {
      started.current = false;
      return;
    }
    if (!started.current) {
      started.current = true;
      tRef.current = 0;
      setT(0);
    }
    if (!running) return;
    let raf = 0;
    let last = performance.now();
    let lastRender = 0;
    const loop = (now: number) => {
      tRef.current = (tRef.current + Math.min(now - last, 100)) % LOOP;
      last = now;
      if (now - lastRender >= 30) {
        lastRender = now;
        setT(tRef.current);
      }
      raf = requestAnimationFrame(loop);
    };
    raf = requestAnimationFrame(loop);
    return () => cancelAnimationFrame(raf);
  }, [running, reduced]);

  const sceneIdx = SCENES.findIndex((s) => t >= s.start && t < s.end);
  const scene = SCENES[Math.max(0, sceneIdx)];
  const fade = reduced ? 1 : t < 350 ? t / 350 : t > LOOP - 700 ? (LOOP - t) / 700 : 1;
  const idx = Math.max(0, sceneIdx);

  return (
    <div className="space-y-3">
      <div
        ref={wrapRef}
        className="relative w-full overflow-hidden rounded-2xl border border-line-strong shadow-pop"
        style={{ aspectRatio: "16 / 10", colorScheme: "light", background: "var(--bg)" }}
        aria-hidden="true"
      >
        <div
          className="absolute left-0 top-0 origin-top-left"
          style={{ width: W, height: H, transform: `scale(${scale})`, visibility: scale ? "visible" : "hidden" }}
        >
          <div className="flex items-center gap-3 border-b border-line bg-surface-2 px-4" style={{ height: CHROME }}>
            <span className="flex gap-1.5">
              <span className="h-3 w-3 rounded-full" style={{ background: "#ef6b5f" }} />
              <span className="h-3 w-3 rounded-full" style={{ background: "#f4bf4f" }} />
              <span className="h-3 w-3 rounded-full" style={{ background: "#61c554" }} />
            </span>
            <span className="mx-auto flex h-7 w-[420px] items-center justify-center rounded-md border border-line bg-surface text-xs text-ink-3">
              {scene.url}
            </span>
            <span className="w-[54px]" />
          </div>
          <div className="relative overflow-hidden bg-bg" style={{ height: H - CHROME, opacity: fade }}>
            {[SceneNew, SceneReview, SceneRun, SceneResult].map((S, i) =>
              i <= idx ? (
                <div
                  key={i}
                  className="absolute inset-0 bg-bg"
                  style={{ zIndex: i, opacity: i === idx ? (reduced ? 1 : easeOut(prog(t - SCENES[i].start, 0, 250))) : 1 }}
                >
                  <S t={t} />
                </div>
              ) : null,
            )}
            {!reduced && <Cursor t={t} />}
          </div>
        </div>
      </div>
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs text-ink-3">Illustrative example with sample data, not a real result.</p>
        {!reduced && (
          <button
            type="button"
            onClick={() => setUserPaused((p) => !p)}
            aria-label={userPaused ? "Play demo animation" : "Pause demo animation"}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-line-strong bg-surface text-ink transition-colors hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent"
          >
            <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4">
              {userPaused ? <path d="M6 4.5v11l9-5.5-9-5.5Z" /> : <path d="M6 4h3v12H6V4Zm5 0h3v12h-3V4Z" />}
            </svg>
          </button>
        )}
      </div>
    </div>
  );
}
