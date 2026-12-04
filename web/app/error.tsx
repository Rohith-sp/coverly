"use client";

import Link from "next/link";
import { ErrorBox } from "@/components/ErrorBox";
import { btn2Cls, btnCls } from "@/components/ui";

export default function GlobalError({ reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <div className="mx-auto max-w-xl py-10">
      <ErrorBox title="Something went wrong" message="An unexpected error interrupted this page. Your saved plans are safe.">
        <button type="button" onClick={reset} className={btnCls}>
          Try again
        </button>
        <Link href="/new" className={btn2Cls}>
          Go home
        </Link>
      </ErrorBox>
    </div>
  );
}
