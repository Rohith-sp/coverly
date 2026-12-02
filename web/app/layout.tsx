import type { Metadata } from "next";
import { Suspense } from "react";
import Link from "next/link";
import { Loading } from "@/components/Loading";
import { UserMenu } from "@/components/UserMenu";
import { isSupabaseAuthConfigured } from "@/lib/supabase/config";
import { createSupabaseServerClient } from "@/lib/supabase/server";
import "./globals.css";

export const metadata: Metadata = {
  title: "Coverly — Shortest YouTube Watch Plan for Any Syllabus",
  description:
    "Turn any study plan into the smallest set of YouTube videos and timestamp ranges that covers every topic in syllabus order.",
};

export default async function RootLayout({ children }: LayoutProps<"/">) {
  const authConfigured = isSupabaseAuthConfigured();
  let initialEmail: string | null = null;

  if (authConfigured) {
    try {
      const supabase = await createSupabaseServerClient();
      const { data } = await supabase.auth.getUser();
      initialEmail = data.user?.email ?? null;
    } catch {
      initialEmail = null;
    }
  }

  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col">
        <header className="sticky top-0 z-20 border-b border-slate-200/80 bg-white/85 backdrop-blur-md dark:border-slate-800/80 dark:bg-slate-950/85">
          <div className="mx-auto flex max-w-4xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
            <Link
              href="/"
              className="group flex items-center gap-2.5 rounded-lg focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-indigo-500"
            >
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-xs transition-transform group-hover:scale-105">
                <svg aria-hidden="true" viewBox="0 0 20 20" fill="currentColor" className="h-4 w-4">
                  <path d="M6.3 3.84A1.5 1.5 0 0 0 4 5.11v9.78a1.5 1.5 0 0 0 2.3 1.27l7.72-4.89a1.5 1.5 0 0 0 0-2.54L6.3 3.84Z" />
                </svg>
              </span>
              <span className="flex flex-col">
                <span className="text-base font-bold tracking-tight text-slate-900 dark:text-slate-50">
                  Coverly
                </span>
                <span className="hidden text-xs text-slate-500 sm:block dark:text-slate-400">
                  Shortest YouTube watch plan for any syllabus
                </span>
              </span>
            </Link>
            <div className="flex items-center gap-2 sm:gap-3">
              <Link
                href="/"
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
              >
                New plan
              </Link>
              <UserMenu
                key={initialEmail ?? "guest"}
                initialEmail={initialEmail}
                authConfigured={authConfigured}
              />
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-4xl flex-1 px-4 py-8 sm:px-6">
          <Suspense fallback={<Loading />}>{children}</Suspense>
        </main>

        <footer className="border-t border-slate-200/80 bg-white/50 dark:border-slate-800/80 dark:bg-slate-950/40">
          <div className="mx-auto flex max-w-4xl flex-col items-start justify-between gap-2 px-4 py-5 text-xs text-slate-500 sm:flex-row sm:items-center sm:px-6 dark:text-slate-400">
            <p>
              <span className="font-semibold text-slate-700 dark:text-slate-300">Coverly</span> ·
              Minimal YouTube timestamp plans in syllabus order
            </p>
            <p>Up to 40 topics per plan · Transcript-verified coverage</p>
          </div>
        </footer>
      </body>
    </html>
  );
}
