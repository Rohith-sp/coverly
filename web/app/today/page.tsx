import type { Metadata } from "next";
import { TodayView } from "@/components/TodayView";
import { h1Cls } from "@/components/ui";

export const metadata: Metadata = {
  title: "Today",
  description: "Today's study sessions across all your plans.",
};

export default function TodayPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <header className="space-y-2">
        <h1 className={h1Cls}>Today</h1>
        <p className="text-sm text-ink-2">
          Today&apos;s sessions from every plan with a schedule, in syllabus order.
        </p>
      </header>
      <TodayView />
    </div>
  );
}
