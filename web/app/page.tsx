import { Suspense } from "react";
import Link from "next/link";
import { NewPlanForm } from "@/components/NewPlanForm";
import { SavedPlansList, SavedPlansLoading } from "@/components/SavedPlansList";
import { StepIndicator } from "@/components/StepIndicator";
import { btn2Cls, btnCls, cardCls } from "@/components/ui";
import { isSupabaseAuthConfigured } from "@/lib/supabase/config";
import { createSupabaseServerClient } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

export default async function HomePage() {
  const authConfigured = isSupabaseAuthConfigured();
  let isAuthenticated = !authConfigured;

  if (authConfigured) {
    try {
      const supabase = await createSupabaseServerClient();
      const { data } = await supabase.auth.getUser();
      isAuthenticated = Boolean(data.user);
    } catch {
      isAuthenticated = false;
    }
  }

  return (
    <div className="space-y-8">
      <div className="space-y-6">
        <StepIndicator current={1} />

        <section className="space-y-2">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl dark:text-slate-50">
            Turn any syllabus into a minimal YouTube watch plan
          </h1>
          <p className="max-w-2xl text-sm leading-relaxed text-slate-600 sm:text-base dark:text-slate-400">
            Paste your course outline or interview prep list. Coverly extracts your topics, checks
            real video transcripts for depth, and selects the shortest set of timestamp ranges in
            syllabus order.
          </p>
        </section>

        {isAuthenticated ? (
          <NewPlanForm />
        ) : (
          <section
            aria-label="Sign in required"
            className={`${cardCls} flex flex-col items-start justify-between gap-5 p-6 sm:flex-row sm:items-center sm:p-7`}
          >
            <div className="space-y-1.5">
              <h2 className="text-lg font-semibold text-slate-900 dark:text-slate-50">
                Sign in to create and save watch plans
              </h2>
              <p className="max-w-xl text-sm leading-relaxed text-slate-600 dark:text-slate-400">
                Sign in or create a free account before pasting your syllabus so your extracted
                topics and timestamped YouTube watch plans are saved to your account.
              </p>
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-2.5">
              <Link href="/login" className={btnCls}>
                Sign in
              </Link>
              <Link href="/login?mode=signup" className={btn2Cls}>
                Create account
              </Link>
            </div>
          </section>
        )}
      </div>

      {isAuthenticated && (
        <Suspense fallback={<SavedPlansLoading />}>
          <SavedPlansList />
        </Suspense>
      )}
    </div>
  );
}
