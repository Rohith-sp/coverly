import type { Metadata } from "next";
import { Suspense } from "react";
import Link from "next/link";
import { SavedPlansList, SavedPlansLoading } from "@/components/SavedPlansList";
import { btnCls, h1Cls } from "@/components/ui";

export const metadata: Metadata = { title: "My plans" };
export const dynamic = "force-dynamic";

export default function PlansPage() {
  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-2">
          <h1 className={h1Cls}>My plans</h1>
          <p className="text-sm text-ink-2">Every syllabus you have turned into a watch plan.</p>
        </div>
        <Link href="/new" className={btnCls}>
          New plan
        </Link>
      </div>
      <Suspense fallback={<SavedPlansLoading />}>
        <SavedPlansList showTitle={false} />
      </Suspense>
    </div>
  );
}
