import type { Metadata } from "next";
import Link from "next/link";
import { btn2Cls, btnCls, cardCls, chipCls, eyebrowCls } from "@/components/ui";
import { ProductDemo } from "@/components/ProductDemo";
import { getViewer } from "@/lib/supabase/viewer";

export const metadata: Metadata = {
  title: { absolute: "Coverly: the shortest YouTube watch plan for any syllabus" },
  description:
    "Paste a study plan. Coverly finds the fewest YouTube videos and exact timestamp ranges that cover every topic, in syllabus order. Free, no ads.",
  openGraph: {
    title: "Coverly: the shortest YouTube watch plan for any syllabus",
    description:
      "Paste a study plan. Get the fewest videos and exact timestamp ranges that cover every topic.",
    type: "website",
  },
};

const STEPS = [
  {
    n: "1",
    title: "Paste your plan",
    body: "Any outline, bullet list or course page. Pick your level, language and an optional hour budget.",
  },
  {
    n: "2",
    title: "Review topics",
    body: "Coverly turns it into a topic tree. Rename, reorder, add or drop topics before anything is searched.",
  },
  {
    n: "3",
    title: "Get timestamps",
    body: "Receive the smallest set of videos and time ranges that cover every topic, in syllabus order.",
  },
] as const;

const FEATURES = [
  {
    title: "Minimal set cover",
    body: "A greedy weighted set cover picks the fewest segments that cover your topics, not the most popular videos.",
  },
  {
    title: "Ranges, not full videos",
    body: "You get start and end timestamps for the part that matters, so you skip the rest.",
  },
  {
    title: "Depth levels",
    body: "Beginner, interview or deep. A topic only counts as covered if a segment reaches the depth you chose.",
  },
  {
    title: "Honest gaps report",
    body: "Topics we could not cover are listed with a reason: no candidates found, below required depth, or over budget.",
  },
  {
    title: "Budget aware",
    body: "Set a number of hours. Coverly stays inside it and tells you which topics did not fit.",
  },
  {
    title: "English and Hindi",
    body: "Search in English, Hindi, or both, depending on how you like to learn.",
  },
] as const;

const WHY = [
  "Every pick is chosen by the set cover algorithm, never by a language model deciding what to recommend.",
  "Segments are matched to your topics using video transcripts where they exist. When they do not, confidence is capped and the result says so.",
  "If something cannot be covered, you see it in the report instead of a padded list.",
  "Free to use, with no ads. Your plans are stored in your account so you can return to them.",
] as const;

const FAQ = [
  {
    q: "Is it really free?",
    a: "Yes. There are no ads and no paid tier. Plans are limited to 40 topics to stay inside free API quotas.",
  },
  {
    q: "How does it choose videos?",
    a: "It tags transcript segments with your topics, scores each segment on engagement, popularity and captions, then greedily picks the segments that cover the most new topics per minute watched.",
  },
  {
    q: "What if a video has no transcript?",
    a: "Coverly falls back to captions, then chapters in the description, then metadata only. Metadata-only matches have lower confidence and may leave topics uncovered.",
  },
  {
    q: "Can I trust the coverage?",
    a: "Coverage is checked against transcripts, but tagging is automated and can be wrong. Treat results as a strong starting point and skim before committing.",
  },
  {
    q: "Do I need an account?",
    a: "Yes, a free account is needed so your topics and results are saved for you to come back to.",
  },
] as const;

function Check() {
  return (
    <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="mt-0.5 h-4 w-4 shrink-0 text-ok">
      <path
        fillRule="evenodd"
        d="M16.7 5.3a1 1 0 0 1 0 1.4l-7.5 7.5a1 1 0 0 1-1.4 0L3.3 9.7a1 1 0 1 1 1.4-1.4l3.8 3.8 6.8-6.8a1 1 0 0 1 1.4 0Z"
        clipRule="evenodd"
      />
    </svg>
  );
}

function Preview() {
  const rows = [
    { topic: "Arrays and hashing", video: "Data Structures Crash Course", range: "02:10 to 18:45", mins: 16 },
    { topic: "Two pointers", video: "Patterns for Coding Interviews", range: "05:30 to 14:20", mins: 9 },
    { topic: "Binary search", video: "Patterns for Coding Interviews", range: "14:20 to 26:00", mins: 12 },
  ];
  const r = 26;
  const c = 2 * Math.PI * r;
  return (
    <div
      role="img"
      aria-label="Example result: three topics covered by two videos, 37 minutes total, 100 percent coverage"
      className={`${cardCls} animate-rise overflow-hidden`}
      style={{ animationDelay: "120ms" }}
    >
      <div className="flex items-center justify-between gap-4 border-b border-line bg-surface-2 px-5 py-4">
        <div>
          <p className={eyebrowCls}>Example watch list</p>
          <p className="mt-1 font-display text-lg font-semibold text-ink">Interview prep, 37 min</p>
        </div>
        <div className="relative h-16 w-16 shrink-0">
          <svg viewBox="0 0 64 64" className="h-16 w-16 -rotate-90" aria-hidden="true">
            <circle cx="32" cy="32" r={r} fill="none" strokeWidth="6" className="stroke-line-strong" />
            <circle
              cx="32"
              cy="32"
              r={r}
              fill="none"
              strokeWidth="6"
              strokeLinecap="round"
              strokeDasharray={c}
              strokeDashoffset={0}
              className="stroke-ok"
            />
          </svg>
          <span className="absolute inset-0 flex items-center justify-center text-sm font-semibold tabular-nums text-ink">
            100%
          </span>
        </div>
      </div>
      <ul aria-hidden="true" className="divide-y divide-line">
        {rows.map((row, i) => (
          <li key={row.topic} className="flex items-start gap-3 px-5 py-3.5">
            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-accent-soft text-xs font-semibold text-accent">
              {i + 1}
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-ink">{row.topic}</p>
              <p className="truncate text-xs text-ink-3">{row.video}</p>
            </div>
            <span className={`${chipCls} shrink-0 font-mono tabular-nums`}>{row.range}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default async function LandingPage() {
  const { signedIn } = await getViewer();
  const ctaHref = signedIn ? "/new" : "/login?next=/new";

  return (
    <div className="space-y-20 sm:space-y-28">
      <section aria-labelledby="hero-heading" className="grid items-center gap-10 lg:grid-cols-2 lg:gap-14">
        <div className="animate-rise space-y-6">
          <p className={eyebrowCls}>Free, no ads</p>
          <h1
            id="hero-heading"
            className="font-display text-4xl font-semibold leading-[1.05] tracking-tight text-ink sm:text-5xl lg:text-6xl"
          >
            The shortest path through any syllabus.
          </h1>
          <p className="max-w-xl text-base leading-relaxed text-ink-2 sm:text-lg">
            Paste what you need to learn. Coverly finds the smallest set of YouTube videos and
            exact timestamp ranges that cover every topic, at the depth you pick, in your
            syllabus order.
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <Link href={ctaHref} className={`${btnCls} px-6 py-3 text-base`}>
              Build my watch list
            </Link>
            <a href="#how" className={`${btn2Cls} px-5 py-3 text-base`}>
              How it works
            </a>
          </div>
        </div>
        <Preview />
      </section>

      <section aria-labelledby="demo-heading" className="mx-auto w-full max-w-4xl space-y-6">
        <div className="max-w-2xl space-y-2">
          <p className={eyebrowCls}>See it work</p>
          <h2 id="demo-heading" className="font-display text-3xl font-semibold tracking-tight text-ink">
            From syllabus to watch list in four steps
          </h2>
          <p className="sr-only">
            An animated example: a syllabus is pasted, topics are reviewed, videos are searched, and a watch list with timestamp ranges appears.
          </p>
        </div>
        <ProductDemo />
      </section>

      <section id="how" aria-labelledby="how-heading" className="scroll-mt-24 space-y-8">
        <div className="max-w-2xl space-y-2">
          <p className={eyebrowCls}>How it works</p>
          <h2 id="how-heading" className="font-display text-3xl font-semibold tracking-tight text-ink">
            Three steps, one watch list
          </h2>
        </div>
        <ol className="grid gap-5 md:grid-cols-3">
          {STEPS.map((s) => (
            <li key={s.n} className={`${cardCls} space-y-2 p-6`}>
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-accent font-display text-sm font-semibold text-accent-ink">
                {s.n}
              </span>
              <h3 className="text-base font-semibold text-ink">{s.title}</h3>
              <p className="text-sm leading-relaxed text-ink-2">{s.body}</p>
            </li>
          ))}
        </ol>
      </section>

      <section aria-labelledby="features-heading" className="space-y-8">
        <div className="max-w-2xl space-y-2">
          <p className={eyebrowCls}>Features</p>
          <h2 id="features-heading" className="font-display text-3xl font-semibold tracking-tight text-ink">
            Built to waste less of your time
          </h2>
        </div>
        <ul className="grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {FEATURES.map((f) => (
            <li key={f.title} className="space-y-1.5 border-t-2 border-line-strong pt-4">
              <h3 className="text-base font-semibold text-ink">{f.title}</h3>
              <p className="text-sm leading-relaxed text-ink-2">{f.body}</p>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="why-heading" className={`${cardCls} grid gap-8 p-6 sm:p-10 lg:grid-cols-2`}>
        <div className="space-y-2">
          <p className={eyebrowCls}>Why Coverly</p>
          <h2 id="why-heading" className="font-display text-3xl font-semibold tracking-tight text-ink">
            Plain about what it does
          </h2>
        </div>
        <ul className="space-y-3">
          {WHY.map((w) => (
            <li key={w} className="flex gap-3 text-sm leading-relaxed text-ink-2">
              <Check />
              <span>{w}</span>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="faq-heading" className="mx-auto w-full max-w-3xl space-y-6">
        <h2 id="faq-heading" className="font-display text-3xl font-semibold tracking-tight text-ink">
          Questions
        </h2>
        <div className="divide-y divide-line rounded-2xl border border-line bg-surface">
          {FAQ.map((f) => (
            <details key={f.q} className="group px-5 py-4">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-4 rounded-lg text-sm font-semibold text-ink focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-accent [&::-webkit-details-marker]:hidden">
                {f.q}
                <svg
                  aria-hidden="true"
                  viewBox="0 0 20 20"
                  fill="currentColor"
                  className="h-4 w-4 shrink-0 text-ink-3 transition-transform group-open:rotate-180"
                >
                  <path d="M5.3 7.3a1 1 0 0 1 1.4 0L10 10.6l3.3-3.3a1 1 0 1 1 1.4 1.4l-4 4a1 1 0 0 1-1.4 0l-4-4a1 1 0 0 1 0-1.4Z" />
                </svg>
              </summary>
              <p className="mt-2 text-sm leading-relaxed text-ink-2">{f.a}</p>
            </details>
          ))}
        </div>
      </section>

      <section
        aria-labelledby="cta-heading"
        className="rounded-3xl border border-accent-line bg-accent-soft px-6 py-12 text-center sm:px-12"
      >
        <h2 id="cta-heading" className="font-display text-3xl font-semibold tracking-tight text-ink sm:text-4xl">
          Stop scrolling playlists. Start with a plan.
        </h2>
        <p className="mx-auto mt-3 max-w-xl text-sm leading-relaxed text-ink-2 sm:text-base">
          Paste your syllabus and get a watch list in a few minutes.
        </p>
        <div className="mt-6">
          <Link href={ctaHref} className={`${btnCls} px-6 py-3 text-base`}>
            Build my watch list
          </Link>
        </div>
      </section>
    </div>
  );
}
