import type { Metadata, Viewport } from "next";
import { Suspense } from "react";
import Link from "next/link";
import { Loading } from "@/components/Loading";
import { LogoMark } from "@/components/Logo";
import { UserMenu } from "@/components/UserMenu";
import { getViewer } from "@/lib/supabase/viewer";
import { Footer } from "@/components/Footer";
import { btnGhostCls } from "@/components/ui";
import { ThemeToggle } from "@/components/ThemeToggle";
import { PRE_PAINT_SCRIPT } from "@/lib/prefs";
import "./globals.css";

export const metadata: Metadata = {
  manifest: "/manifest.webmanifest",
  title: {
    default: "Coverly: the shortest YouTube watch plan for any syllabus",
    template: "%s | Coverly",
  },
  description:
    "Turn any study plan into the smallest set of YouTube videos and timestamp ranges that covers every topic, in syllabus order.",
  openGraph: {
    type: "website",
    siteName: "Coverly",
    title: "Coverly: the shortest YouTube watch plan for any syllabus",
    description:
      "Turn any study plan into the smallest set of YouTube videos and timestamp ranges that covers every topic, in syllabus order.",
  },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f7f5f0" },
    { media: "(prefers-color-scheme: dark)", color: "#100f0d" },
  ],
};

export default async function RootLayout({ children }: LayoutProps<"/">) {
  const { authConfigured, signedIn, email } = await getViewer();
  const showPlans = signedIn;

  return (
    <html lang="en" className="h-full antialiased" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: PRE_PAINT_SCRIPT }} />
      </head>
      <body className="flex min-h-full flex-col">
        <a
          href="#main"
          className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-lg focus:bg-accent focus:px-3 focus:py-2 focus:text-sm focus:font-semibold focus:text-accent-ink"
        >
          Skip to content
        </a>
        <header className="sticky top-0 z-30 border-b border-line bg-bg/80 backdrop-blur-md">
          <div className="mx-auto flex max-w-5xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
            <Link href="/" aria-label="Coverly home" className="group flex items-center gap-2.5 rounded-lg">
              <LogoMark className="h-8 w-8 transition-transform group-hover:-rotate-6" />
              <span className="font-display text-xl font-semibold tracking-tight text-ink">
                Coverly
              </span>
            </Link>
            <nav aria-label="Primary" className="flex items-center gap-1 sm:gap-2">
              {(showPlans || !authConfigured) && (
                <Link href="/today" className={btnGhostCls}>
                  Today
                </Link>
              )}
              {showPlans && (
                <Link href="/plans" className={btnGhostCls}>
                  My plans
                </Link>
              )}
              <Link href="/new" className={`${btnGhostCls} hidden sm:inline-flex`}>
                New plan
              </Link>
              <Link href="/about" className={btnGhostCls}>
                About
              </Link>
              <ThemeToggle />
              <UserMenu
                key={email ?? "guest"}
                initialEmail={email}
                authConfigured={authConfigured}
              />
            </nav>
          </div>
        </header>

        <main id="main" className="mx-auto w-full max-w-5xl flex-1 px-4 py-8 sm:px-6 sm:py-10">
          <Suspense fallback={<Loading />}>{children}</Suspense>
        </main>

<Footer />
      </body>
    </html>
  );
}
