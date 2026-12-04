"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { btn2Cls, btnGhostCls } from "@/components/ui";

export function ResultActions({
  planId,
  markdown,
  links,
}: {
  planId: string;
  markdown: string;
  /** Deep links (with start time) for "Open all". */
  links: string[];
}) {
  const [copyState, setCopyState] = useState<"idle" | "copied" | "failed">("idle");
  const [openNote, setOpenNote] = useState<string | null>(null);

  useEffect(() => {
    if (copyState === "idle") return;
    const t = setTimeout(() => setCopyState("idle"), 2200);
    return () => clearTimeout(t);
  }, [copyState]);

  useEffect(() => {
    if (!openNote) return;
    const t = setTimeout(() => setOpenNote(null), 5000);
    return () => clearTimeout(t);
  }, [openNote]);

  async function onCopy() {
    try {
      await navigator.clipboard.writeText(markdown);
      setCopyState("copied");
    } catch {
      setCopyState("failed");
    }
  }

  function onOpenAll() {
    let opened = 0;
    for (const href of links) {
      const w = window.open(href, "_blank", "noopener,noreferrer");
      if (w) opened += 1;
    }
    if (opened < links.length) {
      setOpenNote(`Your browser blocked ${links.length - opened} tab(s). Allow pop-ups for this site and try again.`);
    }
  }

  return (
    <div className="no-print flex flex-col items-start gap-2 sm:items-end">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={onCopy} className={btn2Cls}>
          <span aria-live="polite">
            {copyState === "copied" ? "Copied" : copyState === "failed" ? "Copy unavailable" : "Copy as Markdown"}
          </span>
        </button>
        {links.length > 1 && (
          <button type="button" onClick={onOpenAll} className={btn2Cls}>
            Open all {links.length}
          </button>
        )}
        <Link href={`/plans/${planId}/review`} className={btnGhostCls}>
          Edit topics
        </Link>
      </div>
      {openNote && (
        <p role="status" className="max-w-xs text-xs text-warn sm:text-right">
          {openNote}
        </p>
      )}
    </div>
  );
}
