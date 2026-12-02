import { createSupabaseBrowserClient } from "./client";
import { isSupabaseAuthConfigured } from "./config";

export async function getAccessToken(): Promise<string | null> {
  if (typeof window === "undefined" || !isSupabaseAuthConfigured()) {
    return null;
  }
  try {
    const supabase = createSupabaseBrowserClient();
    const { data } = await supabase.auth.getSession();
    return data.session?.access_token ?? null;
  } catch {
    return null;
  }
}
