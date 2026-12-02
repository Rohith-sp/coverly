import Link from "next/link";
import { ApiError, getPlan, type PlanOut } from "@/lib/api";
import { ErrorBox } from "@/components/ErrorBox";
import { ReviewEditor } from "@/components/ReviewEditor";
import { StepIndicator } from "@/components/StepIndicator";
import { btn2Cls, btnCls, cardCls } from "@/components/ui";

export const dynamic = "force-dynamic";

export default async function ReviewPage({ params }: PageProps<"/plans/[id]/review">) {
  const { id } = await params;
  let plan: PlanOut;

  try {
    plan = await getPlan(id);
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) {
      return (
        <div className={`${cardCls} space-y-4 p-6`}>
          <h1 className="text-xl font-bold text-slate-900 dark:text-slate-50">Plan not found</h1>
          <p className="text-sm text-slate-600 dark:text-slate-400">
            This study plan does not exist or may have expired.
          </p>
          <div className="flex flex-wrap gap-3">
            <Link href="/" className={btnCls}>
              Start a new plan
            </Link>
          </div>
        </div>
      );
    }

    return (
      <div className="space-y-4">
        <ErrorBox
          title="Could not load study plan"
          message={err instanceof Error ? err.message : "Failed to load plan."}
        >
          <Link href="/" className={btn2Cls}>
            Start a new plan
          </Link>
        </ErrorBox>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <StepIndicator current={2} />
      <ReviewEditor plan={plan} />
    </div>
  );
}
