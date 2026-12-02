import { isSupabaseAuthConfigured } from "./config";
import { createSupabaseServerClient } from "./server";

export async function getAccessToken(): Promise<string | null> {
  if (!isSupabaseAuthConfigured()) {
    return null;
  }
  try {
    const supabase = await createSupabaseServerClient();
    const { data } = await supabase.auth.getSession();
    return data.session?.access_token ?? null;
  } catch {
    return null;
  }
}
