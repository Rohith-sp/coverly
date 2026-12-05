import type { Metadata } from "next";
import { SettingsView } from "@/components/SettingsView";
import { getViewer } from "@/lib/supabase/viewer";
import { h1Cls } from "@/components/ui";

export const metadata: Metadata = {
  title: "Settings",
  description: "Appearance, plan defaults, calendar sync, reminders and account settings.",
};

export default async function SettingsPage() {
  const { authConfigured, signedIn, email } = await getViewer();
  return (
    <div className="mx-auto max-w-2xl space-y-8">
      <header className="space-y-2">
        <h1 className={h1Cls}>Settings</h1>
        <p className="text-base text-ink-2">Stored in this browser only.</p>
      </header>
      <SettingsView authConfigured={authConfigured} signedIn={signedIn} email={email} />
    </div>
  );
}
