import { PageSkeleton } from "@/components/Loading";
import { StepIndicator } from "@/components/StepIndicator";

export default function ReviewLoading() {
  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <StepIndicator current={2} />
      <PageSkeleton />
    </div>
  );
}
