import Link from "next/link";
import { btnCls } from "@/components/ui";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-xl space-y-4 py-16 text-center">
      <p className="font-display text-5xl font-semibold text-accent">404</p>
      <h1 className="font-display text-2xl font-semibold text-ink">This page does not exist</h1>
      <Link href="/new" className={btnCls}>
        Back to Coverly
      </Link>
    </div>
  );
}
