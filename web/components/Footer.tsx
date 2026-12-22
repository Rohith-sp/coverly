import Link from "next/link";

const linkCls =
  "rounded-md text-ink-2 underline-offset-4 transition-colors hover:text-ink hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent";

export function Footer() {
  return (
    <footer className="no-print border-t border-line">
      <div className="mx-auto flex max-w-5xl flex-col gap-4 px-4 py-8 text-sm text-ink-3 sm:flex-row sm:items-start sm:justify-between sm:px-6">
        <div className="max-w-xs space-y-1">
          <p className="font-display text-base font-semibold text-ink">Coverly</p>
          <p className="text-xs leading-relaxed">
            Picks the fewest videos that cover your whole syllabus. Free, no ads. Up to 40 topics
            per plan.
          </p>
        </div>
        <nav aria-label="Footer">
          <ul className="flex flex-wrap gap-x-6 gap-y-2">
            <li>
              <Link href="/about" className={linkCls}>
                About
              </Link>
            </li>
            <li>
              <Link href="/privacy" className={linkCls}>
                Privacy
              </Link>
            </li>
            <li>
              <Link href="/terms" className={linkCls}>
                Terms
              </Link>
            </li>
            <li>
              <Link href="/settings" className={linkCls}>
                Settings
              </Link>
            </li>
            <li>
              <a href="https://github.com/Rohith-sp/coverly" target="_blank" rel="noopener noreferrer" className={linkCls}>
                GitHub
              </a>
            </li>
          </ul>
        </nav>
      </div>
    </footer>
  );
}
