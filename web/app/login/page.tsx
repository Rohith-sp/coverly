import { AuthForm, type AuthMode } from "@/components/AuthForm";
import { isSupabaseAuthConfigured, sanitizeNextPath } from "@/lib/supabase/config";
import { createSupabaseServerClient } from "@/lib/supabase/server";

export const dynamic = "force-dynamic";

function parseMode(raw: string | undefined): AuthMode {
  if (raw === "signup" || raw === "forgot" || raw === "reset") {
    return raw;
  }
  return "signin";
}

export default async function LoginPage({
  searchParams,
}: {
  searchParams: Promise<{ next?: string; error?: string; mode?: string }>;
}) {
  const params = await searchParams;
  const initialMode = parseMode(params.mode);
  const nextPath = sanitizeNextPath(params.next);
  const initialError = params.error ?? null;

  let hasRecoverySession = false;
  if (initialMode === "reset" && isSupabaseAuthConfigured()) {
    try {
      const supabase = await createSupabaseServerClient();
      const { data } = await supabase.auth.getUser();
      hasRecoverySession = Boolean(data.user);
    } catch {
      hasRecoverySession = false;
    }
  }

  return (
    <div className="py-4 sm:py-8">
      <AuthForm
        initialMode={initialMode}
        nextPath={nextPath}
        initialError={initialError}
        hasRecoverySession={hasRecoverySession}
      />
    </div>
  );
}
