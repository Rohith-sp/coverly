import type { Metadata } from "next";
import Link from "next/link";
import { ApiError, getPlan, type PlanOut } from "@/lib/api";
import { ErrorBox } from "@/components/ErrorBox";
import { ReviewEditor } from "@/components/ReviewEditor";
import { StepIndicator } from "@/components/StepIndicator";
import { btn2Cls, btnCls, cardCls } from "@/components/ui";

export const metadata: Metadata = { title: "Review topics" };
export const dynamic = "force-dynamic";

export default async function ReviewPage({ params }: PageProps<"/plans/[id]/review">) {
  const { id } = await params;
  let plan: PlanOut;

  try {
    plan = await getPlan(id);
  } catch (err) {
    if (err instanceof ApiError && (err.status === 404 || err.status === 403)) {
      return (
        <div className="mx-auto max-w-3xl space-y-6">
          <StepIndicator current={2} />
          <div className={`${cardCls} space-y-4 p-8`}>
            <h1 className="font-display text-2xl font-semibold text-ink">Plan not found</h1>
            <p className="text-sm text-ink-2">
              This plan does not exist, was removed, or belongs to another account.
            </p>
            <Link href="/new" className={btnCls}>
              Start a new plan
            </Link>
          </div>
        </div>
      );
    }

    return (
      <div className="mx-auto max-w-3xl space-y-6">
        <StepIndicator current={2} />
        <ErrorBox
          title="Could not load this plan"
          message={err instanceof Error ? err.message : "Failed to load plan."}
        >
          <Link href={`/plans/${id}/review`} className={btn2Cls}>
            Try again
          </Link>
          <Link href="/new" className={btn2Cls}>
            Start a new plan
          </Link>
        </ErrorBox>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <StepIndicator current={2} planId={id} />
      <ReviewEditor plan={plan} />
    </div>
  );
}
