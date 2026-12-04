"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { createSupabaseBrowserClient } from "@/lib/supabase/client";
import { btn2Cls, btnCls } from "@/components/ui";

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
    } = supabase.auth.onAuthStateChange((event, session) => {
      // INITIAL_SESSION can briefly be null before cookies hydrate; trust server value then.
      if (event === "INITIAL_SESSION" && !session) return;
      setEmail(session?.user?.email ?? null);
    });
    return () => subscription.unsubscribe();
  }, [authConfigured]);

  if (!authConfigured) return null;

  async function handleSignOut() {
    setBusy(true);
    try {
      const supabase = createSupabaseBrowserClient();
      await supabase.auth.signOut();
      setEmail(null);
      router.replace("/login");
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  if (!email) {
    return (
      <Link href="/login" className={`${btnCls} px-3.5 py-1.5`}>
        Sign in
      </Link>
    );
  }

  return (
    <div className="flex items-center gap-2">
      <span
        title={email}
        aria-hidden="true"
        className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full border border-line-strong bg-surface-2 text-xs font-semibold uppercase text-ink-2 sm:hidden"
      >
        {email.charAt(0)}
      </span>
      <span title={email} className="hidden max-w-[180px] truncate text-xs text-ink-3 sm:inline">
        {email}
      </span>
      <Link href="/settings" className="rounded-lg px-2 py-1.5 text-xs font-medium text-ink-2 hover:bg-surface-2 hover:text-ink">
        Settings
      </Link>
      <button
        type="button"
        disabled={busy}
        onClick={() => void handleSignOut()}
        className={`${btn2Cls} px-3 py-1.5 text-xs`}
      >
        {busy ? "Signing out..." : "Sign out"}
      </button>
    </div>
  );
}
