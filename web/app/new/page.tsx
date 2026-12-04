import type { Metadata } from "next";
import { Suspense } from "react";
import Link from "next/link";
import { NewPlanForm } from "@/components/NewPlanForm";
import { SavedPlansList, SavedPlansLoading } from "@/components/SavedPlansList";
import { StepIndicator } from "@/components/StepIndicator";
import { btn2Cls, btnCls, cardCls, h1Cls } from "@/components/ui";
import { getViewer } from "@/lib/supabase/viewer";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "New plan",
  description: "Paste a study plan and get the smallest set of YouTube timestamp ranges that covers it.",
};

const HOW = [
  {
    n: "1",
    title: "Paste your plan",
    body: "Any outline, bullet list or course page. We turn it into a clean topic tree.",
  },
  {
    n: "2",
    title: "Review the topics",
    body: "Rename, reorder, add or drop topics before anything is searched.",
  },
  {
    n: "3",
    title: "Watch the minimum",
    body: "Transcript-checked timestamp ranges that cover every topic, in syllabus order.",
  },
] as const;

export default async function NewPlanPage() {
  const { signedIn } = await getViewer();

  return (
    <div className="space-y-12">
      <div className="mx-auto max-w-3xl space-y-8">
        <StepIndicator current={1} />

        <section className="space-y-4">
          <h1 className={h1Cls}>The shortest path through any syllabus.</h1>
          <p className="max-w-2xl text-base leading-relaxed text-ink-2 sm:text-lg">
            Paste what you need to learn. Coverly finds the smallest set of YouTube videos and
            exact timestamp ranges that cover every topic, at the depth you pick, in the order of
            your syllabus.
          </p>
        </section>

        {signedIn ? (
          <NewPlanForm />
        ) : (
          <section
            aria-label="Sign in required"
            className={`${cardCls} flex flex-col items-start justify-between gap-5 p-6 sm:flex-row sm:items-center sm:p-8`}
          >
            <div className="space-y-1.5">
              <h2 className="font-display text-xl font-semibold text-ink">
                Sign in to build a watch plan
              </h2>
              <p className="max-w-md text-sm leading-relaxed text-ink-2">
                A free account keeps your topics and results saved so you can come back to them.
              </p>
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-2.5">
              <Link href="/login?next=/new" className={btnCls}>
                Sign in
              </Link>
              <Link href="/login?mode=signup&next=/new" className={btn2Cls}>
                Create account
              </Link>
            </div>
          </section>
        )}
      </div>

      <section aria-labelledby="how-heading" className="mx-auto max-w-3xl">
        <h2 id="how-heading" className="sr-only">
          How it works
        </h2>
        <ol className="grid gap-5 sm:grid-cols-3">
          {HOW.map((step) => (
            <li key={step.n} className="space-y-1.5 border-t-2 border-line-strong pt-3">
              <p className="font-display text-sm font-semibold text-accent">{step.n}</p>
              <p className="text-sm font-semibold text-ink">{step.title}</p>
              <p className="text-sm leading-relaxed text-ink-3">{step.body}</p>
            </li>
          ))}
        </ol>
      </section>

      {signedIn && (
        <div className="mx-auto max-w-3xl">
          <Suspense fallback={<SavedPlansLoading />}>
            <SavedPlansList limit={4} />
          </Suspense>
        </div>
      )}
    </div>
  );
}
