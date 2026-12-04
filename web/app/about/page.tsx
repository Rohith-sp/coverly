import type { Metadata } from "next";
import Link from "next/link";
import { btnCls, h1Cls } from "@/components/ui";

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

const sectionH = "font-display text-2xl font-semibold tracking-tight text-ink";
const p = "text-base leading-relaxed text-ink-2";

export default function AboutPage() {
  return (
    <article className="mx-auto max-w-2xl space-y-10">
      <header className="animate-rise space-y-4">
        <h1 className={h1Cls}>About Coverly</h1>
        <p className="text-lg leading-relaxed text-ink-2">
          Coverly turns a study plan into the smallest set of YouTube videos and timestamp
          ranges that covers every topic, in the order of your syllabus. It is free and has no
          ads.
        </p>
      </header>

      <section aria-labelledby="algo" className="space-y-3">
        <h2 id="algo" className={sectionH}>
          How the algorithm works
        </h2>
        <p className={p}>
          Your plan is parsed into a list of topics that you can edit. For each topic Coverly
          runs one YouTube search, then splits the top videos into segments using chapters when
          they exist, or fixed time windows when they do not.
        </p>
        <p className={p}>
          A language model tags each segment with the topics it covers and how deeply, using only
          topics from your plan. A segment counts for a topic only if its depth meets the level
          you chose and its confidence is high enough. Each segment also gets a quality score
          from engagement, popularity and caption availability.
        </p>
        <p className={p}>
          A greedy weighted set cover then repeatedly picks the segment that covers the most
          uncovered topics per minute of cost, until everything is covered, the budget is used,
          or nothing left adds anything. Redundant picks are pruned, adjacent ranges of the same
          video are merged, and the result is ordered by syllabus position. The model never
          chooses the final videos.
        </p>
      </section>

      <section aria-labelledby="data" className="space-y-3">
        <h2 id="data" className={sectionH}>
          What data it uses
        </h2>
        <p className={p}>
          Coverly uses the YouTube Data API and publicly available video transcripts. Nothing is
          scraped from YouTube pages. API keys stay on the server and are never sent to your
          browser.
        </p>
      </section>

      <section aria-labelledby="limits" className="space-y-3">
        <h2 id="limits" className={sectionH}>
          Limitations
        </h2>
        <ul className="list-disc space-y-2 pl-5 text-base leading-relaxed text-ink-2">
          <li>Some videos have no transcript. Those matches are lower confidence.</li>
          <li>Automated tagging can be wrong, so skim a range before relying on it.</li>
          <li>Coverage can be partial. Uncovered topics are listed with a reason.</li>
          <li>Plans are limited to 40 topics, and search quotas can reduce results.</li>
        </ul>
      </section>

      <section aria-labelledby="privacy-heading" id="privacy" className="scroll-mt-24 space-y-3">
        <h2 id="privacy-heading" className={sectionH}>
          Privacy
        </h2>
        <p className={p}>
          The plans you submit and their results are stored against your account so you can come
          back to them. Your plan text is sent to a language model provider to parse topics and
          tag segments. There are no ads.
        </p>
      </section>

      <div>
        <Link href="/new" className={btnCls}>
          Build my watch list
        </Link>
      </div>
    </article>
  );
}
