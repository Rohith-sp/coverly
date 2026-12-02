import { Loading } from "@/components/Loading";
import { StepIndicator } from "@/components/StepIndicator";

export default function ResultLoading() {
  return (
    <div className="space-y-6">
      <StepIndicator current={3} />
      <Loading label="Loading your watch plan..." />
    </div>
  );
}
