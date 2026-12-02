"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { createSupabaseBrowserClient } from "@/lib/supabase/client";

interface UserMenuProps {
  initialEmail: string | null;
  authConfigured: boolean;
}

export function UserMenu({ initialEmail, authConfigured }: UserMenuProps) {
  const router = useRouter();
  const [email, setEmail] = useState<string | null>(initialEmail);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!authConfigured) return;
    const supabase = createSupabaseBrowserClient();
    const {
      data: { subscription },
    } = supabase.auth.onAuthStateChange((_event, session) => {
      setEmail(session?.user?.email ?? null);
    });
    return () => {
      subscription.unsubscribe();
    };
  }, [authConfigured]);

  if (!authConfigured) {
    return null;
  }

  async function handleSignOut() {
    setBusy(true);
    try {
      const supabase = createSupabaseBrowserClient();
      await supabase.auth.signOut();
      setEmail(null);
      router.push("/login");
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  if (!email) {
    return (
      <Link
        href="/login"
        className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-xs transition-colors hover:bg-indigo-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500"
      >
        Sign in
      </Link>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <span
        title={email}
        className="hidden max-w-[180px] truncate text-xs font-medium text-slate-600 sm:inline dark:text-slate-300"
      >
        {email}
      </span>
      <button
        type="button"
        disabled={busy}
        onClick={() => void handleSignOut()}
        className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-500 disabled:cursor-not-allowed disabled:opacity-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
      >
        {busy ? "Signing out..." : "Sign out"}
      </button>
    </div>
  );
}
