import type { Metadata } from "next";
import Link from "next/link";
import { btn2Cls, btnCls, cardCls, chipCls, eyebrowCls } from "@/components/ui";

export const metadata: Metadata = {
  title: "About",
  description:
    "What Coverly is, how its set cover algorithm picks videos, what data it uses, and where it falls short.",
  openGraph: {
    title: "About Coverly",
    description: "How Coverly turns a syllabus into the fewest videos and timestamp ranges.",
    type: "article",
  },
};

const h2Cls = "font-display text-3xl font-semibold leading-tight tracking-tight text-ink sm:text-4xl";
const leadCls = "max-w-2xl text-base leading-relaxed text-ink-2 sm:text-lg";

type IconName =
  | "text" | "parse" | "tree" | "search" | "meta" | "caption" | "scissors" | "tag"
  | "gauge" | "cover" | "sort" | "list";

function Icon({ name }: { name: IconName }) {
  const paths: Record<IconName, React.ReactNode> = {
    text: <path d="M4 6h16M4 12h16M4 18h10" />,
    parse: <path d="M9 3H7a2 2 0 0 0-2 2v4a2 2 0 0 1-2 2 2 2 0 0 1 2 2v4a2 2 0 0 0 2 2h2M15 3h2a2 2 0 0 1 2 2v4a2 2 0 0 0 2 2 2 2 0 0 0-2 2v4a2 2 0 0 1-2 2h-2" />,
    tree: <path d="M12 3v6M12 9H6v4M12 9h6v4M6 13v4M18 13v4" />,
    search: <><circle cx="11" cy="11" r="6" /><path d="m20 20-4.2-4.2" /></>,
    meta: <><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M3 9h18M8 14h8" /></>,
    caption: <><rect x="3" y="5" width="18" height="14" rx="2" /><path d="M7 11h4M13 11h4M7 15h2M11 15h6" /></>,
    scissors: <><circle cx="6" cy="6" r="2.5" /><circle cx="6" cy="18" r="2.5" /><path d="M8 7.5 20 17M8 16.5 20 7" /></>,
    tag: <><path d="M3 12V4h8l10 10-8 8z" /><circle cx="7.5" cy="8.5" r="1" /></>,
    gauge: <><path d="M4 16a8 8 0 1 1 16 0" /><path d="m12 16 4-5" /></>,
    cover: <><circle cx="9" cy="12" r="6" /><circle cx="15" cy="12" r="6" /></>,
    sort: <path d="M4 7h10M4 12h7M4 17h4M18 5v14m0 0-3-3m3 3 3-3" />,
    list: <><path d="M9 6h11M9 12h11M9 18h11" /><circle cx="4.5" cy="6" r="1" /><circle cx="4.5" cy="12" r="1" /><circle cx="4.5" cy="18" r="1" /></>,
  };
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className="h-5 w-5" aria-hidden="true">
      {paths[name]}
    </svg>
  );
}

interface Stage {
  icon: IconName;
  title: string;
  tag: string;
  body: string;
  core?: boolean;
}

const STAGES: readonly Stage[] = [
  { icon: "text", title: "Plan text", tag: "Input", body: "Your syllabus, a target level and an optional time budget." },
  { icon: "parse", title: "Parse", tag: "LLM, large model", body: "Turns the text into an ordered module and topic outline." },
  { icon: "tree", title: "Topic tree", tag: "You review", body: "Edit, rename or drop topics. Up to 40 per plan." },
  { icon: "search", title: "Search", tag: "YouTube Data API", body: "One search per topic. Results cached for 7 days." },
  { icon: "meta", title: "Metadata", tag: "videos.list x50", body: "Durations, views, likes and captions, fetched in batches of 50." },
  { icon: "caption", title: "Transcripts", tag: "Fallback chain", body: "Manual captions, then auto, then description chapters, then metadata only." },
  { icon: "scissors", title: "Segments", tag: "Chapters or ~240 s", body: "Split by chapters when present, else fixed time windows." },
  { icon: "tag", title: "Tag", tag: "LLM, small model", body: "Labels each segment with topic ids and depth. Closed vocabulary, batched." },
  { icon: "gauge", title: "Score q(s)", tag: "Quality", body: "Engagement, popularity, recency and caption availability." },
  { icon: "cover", title: "Greedy set cover", tag: "Core, no LLM", body: "Repeatedly picks the segment with the most new coverage per cost.", core: true },
  { icon: "sort", title: "Prune, merge, order", tag: "Cleanup", body: "Drops redundant picks, joins adjacent ranges, sorts by syllabus." },
  { icon: "list", title: "Watch list", tag: "Output", body: "Timestamp ranges plus any uncovered topics with a reason." },
];

const STACK = [
  { name: "Next.js", note: "App Router, TypeScript, Tailwind" },
  { name: "FastAPI", note: "Python 3.12, Uvicorn" },
  { name: "Postgres / Supabase", note: "Auth and storage (SQLite for local dev)" },
  { name: "Groq", note: "Free-tier LLMs for parsing and tagging" },
  { name: "YouTube Data API v3", note: "Search and video metadata" },
  { name: "youtube-transcript-api", note: "Transcript access, isolated in one module" },
] as const;

const PRINCIPLES = [
  { title: "Partial results over failure", body: "Missing transcripts or quota errors lower coverage. The job still finishes and lists what it could not cover." },
  { title: "Closed vocabulary", body: "The tagger may only return topic ids from your plan. Anything else is rejected." },
  { title: "The model never picks videos", body: "Set cover is plain code. The LLM only parses and tags." },
  { title: "Quota-frugal", body: "One search per topic, batched metadata, cached searches, permanent transcript cache." },
  { title: "Secrets stay server-side", body: "API keys never reach the browser. The frontend only talks to our API." },
  { title: "Free tier friendly", body: "Only the top videos per topic are tagged, with trimmed text and batched calls." },
] as const;

const LEVELS = [
  { name: "Beginner", depth: 1, note: "Deep dives cost 20% more" },
  { name: "Interview", depth: 2, note: "Trade-offs and patterns" },
  { name: "Deep", depth: 3, note: "Internals and edge cases" },
] as const;

const LIMITS = [
  "Some videos have no transcript. Those matches are lower confidence.",
  "Automated tagging can be wrong, so skim a range before relying on it.",
  "Coverage can be partial. Uncovered topics are listed with a reason.",
  "Plans are limited to 40 topics, and search quotas can reduce results.",
] as const;

function Divider() {
  return <hr className="border-0 border-t border-line" />;
}

function PipelineNode({ stage, n }: { stage: Stage; n: number }) {
  const core = stage.core;
  return (
    <li className="relative flex gap-4 lg:block">
      <div
        className={`${core ? "border-accent bg-accent-soft shadow-pop" : "border-line bg-surface shadow-card"} relative h-full flex-1 rounded-2xl border p-4`}
      >
        <div className="mb-3 flex items-center justify-between">
          <span
            className={`${core ? "bg-accent text-accent-ink" : "bg-surface-2 text-ink-2"} flex h-9 w-9 items-center justify-center rounded-xl`}
          >
            <Icon name={stage.icon} />
          </span>
          <span className="font-mono text-xs font-semibold text-ink-3">{String(n).padStart(2, "0")}</span>
        </div>
        <h3 className="font-display text-base font-semibold text-ink">{stage.title}</h3>
        <p className={`${core ? "text-accent" : "text-ink-3"} mt-0.5 text-xs font-semibold`}>{stage.tag}</p>
        <p className="mt-2 text-sm leading-relaxed text-ink-2">{stage.body}</p>
        {core && (
          <span className="absolute -top-2.5 right-3 rounded-full bg-accent px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-accent-ink">
            Core
          </span>
        )}
      </div>
    </li>
  );
}

export default function AboutPage() {
  return (
    <article className="mx-auto max-w-5xl space-y-20 sm:space-y-24">
      <header className="animate-rise relative space-y-6 pt-4 sm:pt-10">
        <p className={eyebrowCls}>About Coverly</p>
        <h1 className="max-w-3xl font-display text-4xl font-semibold leading-[1.05] tracking-tight text-ink sm:text-6xl">
          Watch the <span className="text-accent">minimum</span>. Learn the whole syllabus.
        </h1>
        <p className={leadCls}>
          Coverly turns a study plan into the smallest set of YouTube videos and timestamp ranges
          that covers every topic, in syllabus order. Free, no ads.
        </p>
        <div className="flex flex-wrap items-center gap-3 pt-2">
          <Link href="/new" className={btnCls}>
            Build my watch list
          </Link>
          <a href="#architecture" className={btn2Cls}>
            See how it works
          </a>
        </div>
      </header>

      <Divider />

      <section id="architecture" aria-labelledby="arch-h" className="scroll-mt-24 space-y-8">
        <div className="space-y-3">
          <p className={eyebrowCls}>Architecture</p>
          <h2 id="arch-h" className={h2Cls}>From pasted text to a watch list</h2>
          <p className={leadCls}>
            Twelve small stages, each doing one job. The language model handles only parsing and
            tagging. The final choice comes from deterministic code.
          </p>
        </div>
        <ol className="relative grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {STAGES.map((s, i) => (
            <PipelineNode key={s.title} stage={s} n={i + 1} />
          ))}
        </ol>
        <p className="flex items-center gap-2 text-xs text-ink-3">
          <span className="relative inline-block h-1 w-16 overflow-hidden rounded-full bg-line">
            <span className="bar-active absolute inset-0 bg-accent" />
          </span>
          Read left to right, top to bottom.
        </p>
      </section>

      <Divider />

      <section aria-labelledby="algo-h" className="space-y-8">
        <div className="space-y-3">
          <p className={eyebrowCls}>The algorithm</p>
          <h2 id="algo-h" className={h2Cls}>Greedy weighted set cover</h2>
          <p className={leadCls}>
            Every segment gets a quality score and a cost. Coverly repeatedly picks the segment
            with the most newly covered topics per unit of cost, until everything is covered, the
            budget runs out, or nothing left adds anything.
          </p>
        </div>
        <div className="grid gap-4 lg:grid-cols-2">
          <div className={`${cardCls} space-y-3 p-5 sm:p-6`}>
            <p className={eyebrowCls}>Quality</p>
            <pre className="overflow-x-auto rounded-xl border border-line bg-surface-2 p-4 font-mono text-sm leading-relaxed text-ink">
{`q(s) = 0.5
     + 0.4 · engagement
     + 0.3 · popularity
     + 0.2 · recency
     + 0.1 · captions`}
            </pre>
            <p className="text-sm leading-relaxed text-ink-2">
              Each term is normalized to 0 to 1. Recency is a constant 1.0 for now.
            </p>
          </div>
          <div className={`${cardCls} space-y-3 p-5 sm:p-6`}>
            <p className={eyebrowCls}>Cost</p>
            <pre className="overflow-x-auto rounded-xl border border-line bg-surface-2 p-4 font-mono text-sm leading-relaxed text-ink">
{`cost(s) = minutes / q(s)
        + switch_penalty

pick max  new_covered / cost`}
            </pre>
            <p className="text-sm leading-relaxed text-ink-2">
              The switch penalty is 2 minutes when the video is not already selected, otherwise 0.
              A segment counts for a topic only if its depth meets your level and its confidence
              is at least 0.6.
            </p>
          </div>
        </div>
        <div className="grid gap-3 sm:grid-cols-3">
          {LEVELS.map((l) => (
            <div key={l.name} className="flex items-center gap-4 rounded-2xl border border-line bg-surface-2 p-4">
              <span className="font-display text-3xl font-semibold text-accent">{l.depth}</span>
              <div>
                <p className="text-sm font-semibold text-ink">
                  {l.name} <span className="font-mono text-xs font-normal text-ink-3">requires depth {l.depth}</span>
                </p>
                <p className="text-xs text-ink-3">{l.note}</p>
              </div>
            </div>
          ))}
        </div>
      </section>

      <Divider />

      <section aria-labelledby="stack-h" className="space-y-8">
        <div className="space-y-3">
          <p className={eyebrowCls}>Stack</p>
          <h2 id="stack-h" className={h2Cls}>Built on boring, reliable parts</h2>
        </div>
        <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {STACK.map((s) => (
            <li key={s.name} className={`${cardCls} p-5`}>
              <p className="font-display text-lg font-semibold text-ink">{s.name}</p>
              <p className="mt-1 text-sm text-ink-3">{s.note}</p>
            </li>
          ))}
        </ul>
      </section>

      <Divider />

      <section aria-labelledby="princ-h" className="space-y-8">
        <div className="space-y-3">
          <p className={eyebrowCls}>Principles</p>
          <h2 id="princ-h" className={h2Cls}>How it is built to behave</h2>
        </div>
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {PRINCIPLES.map((p) => (
            <li key={p.title} className={`${cardCls} space-y-2 border-t-2 border-t-accent p-5`}>
              <p className="text-sm font-semibold text-ink">{p.title}</p>
              <p className="text-sm leading-relaxed text-ink-2">{p.body}</p>
            </li>
          ))}
        </ul>
      </section>

      <Divider />

      <div className="grid gap-6 lg:grid-cols-2">
        <section id="privacy" aria-labelledby="privacy-h" className={`${cardCls} scroll-mt-24 space-y-3 p-6 sm:p-8`}>
          <p className={eyebrowCls}>Data and privacy</p>
          <h2 id="privacy-h" className="font-display text-2xl font-semibold text-ink">What it uses and stores</h2>
          <ul className="space-y-2 text-sm leading-relaxed text-ink-2">
            <li>Uses the YouTube Data API and public transcripts. Nothing is scraped from YouTube pages.</li>
            <li>Your plans and results are stored against your account so you can return to them.</li>
            <li>Plan text is sent to a language model provider to parse topics and tag segments.</li>
            <li>API keys stay on the server. There are no ads.</li>
          </ul>
        </section>
        <section aria-labelledby="limits-h" className={`${cardCls} space-y-3 p-6 sm:p-8`}>
          <p className={eyebrowCls}>Limitations</p>
          <h2 id="limits-h" className="font-display text-2xl font-semibold text-ink">Where it falls short</h2>
          <ul className="space-y-2 text-sm leading-relaxed text-ink-2">
            {LIMITS.map((l) => (
              <li key={l} className="flex gap-2">
                <span className={`${chipCls} h-5 w-5 shrink-0 justify-center px-0`} aria-hidden="true">!</span>
                {l}
              </li>
            ))}
          </ul>
        </section>
      </div>

      <section className="rounded-3xl border border-accent-line bg-accent-soft p-8 text-center sm:p-14">
        <h2 className="mx-auto max-w-xl font-display text-3xl font-semibold tracking-tight text-ink sm:text-4xl">
          Paste a syllabus. Get the shortest path through it.
        </h2>
        <div className="mt-6">
          <Link href="/new" className={btnCls}>
            Build my watch list
          </Link>
        </div>
      </section>
    </article>
  );
}
