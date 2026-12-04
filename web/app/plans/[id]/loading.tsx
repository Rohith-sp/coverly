import { PageSkeleton } from "@/components/Loading";
import { StepIndicator } from "@/components/StepIndicator";

export default function ResultLoading() {
  return (
    <div className="space-y-8">
      <StepIndicator current={3} />
      <PageSkeleton rows={4} />
    </div>
  );
}
