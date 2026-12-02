"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { btn2Cls } from "@/components/ui";

export function ResultActions({
  planId,
  markdown,
}: {
  planId: string;
  markdown: string;
}) {
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");

  useEffect(() => {
    if (copyState === "idle") return;
    const timer = setTimeout(() => setCopyState("idle"), 2000);
    return () => clearTimeout(timer);
  }, [copyState]);

  async function onCopy() {
    try {
      await navigator.clipboard.writeText(markdown);
      setCopyState("copied");
    } catch {
      setCopyState("failed");
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2.5">
      <button type="button" onClick={onCopy} className={btn2Cls}>
        {copyState === "copied" ? (
          <>
            <span aria-hidden="true" className="text-emerald-600 dark:text-emerald-400">
              ✓
            </span>
            <span>Copied!</span>
          </>
        ) : copyState === "failed" ? (
          <span>Copy unavailable</span>
        ) : (
          <>
            <svg
              aria-hidden="true"
              viewBox="0 0 20 20"
              fill="currentColor"
              className="h-4 w-4 text-slate-500 dark:text-slate-400"
            >
              <path d="M7 3.5A1.5 1.5 0 0 1 8.5 2h3.879a1.5 1.5 0 0 1 1.06.44l3.122 3.12A1.5 1.5 0 0 1 17 6.622V12.5a1.5 1.5 0 0 1-1.5 1.5h-1v-3.379a3 3 0 0 0-.879-2.121L10.5 5.379A3 3 0 0 0 8.379 4.5H7v-1Z" />
              <path d="M4.5 6A1.5 1.5 0 0 0 3 7.5v9A1.5 1.5 0 0 0 4.5 18h7a1.5 1.5 0 0 0 1.5-1.5v-5.879a1.5 1.5 0 0 0-.44-1.06L9.44 6.439A1.5 1.5 0 0 0 8.378 6H4.5Z" />
            </svg>
            <span>Copy as Markdown</span>
          </>
        )}
      </button>

      <Link href={`/plans/${planId}/review`} className={btn2Cls}>
        Edit topics &amp; re-run
      </Link>

      <Link
        href="/"
        className="inline-flex items-center justify-center rounded-lg px-3 py-2 text-sm font-medium text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100"
      >
        New plan
      </Link>
    </div>
  );
}
