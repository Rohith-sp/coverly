import { Loading } from "@/components/Loading";
import { StepIndicator } from "@/components/StepIndicator";

export default function ReviewLoading() {
  return (
    <div className="space-y-6">
      <StepIndicator current={2} />
      <Loading label="Loading extracted topics..." />
    </div>
  );
}
