export interface SupabaseConfig {
  url: string;
  anonKey: string;
}

export function getSupabaseConfig(): SupabaseConfig | null {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL?.trim() ?? "";
  const anonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY?.trim() ?? "";
  if (!url || !anonKey) {
    return null;
  }
  return { url, anonKey };
}

export function isSupabaseAuthConfigured(): boolean {
  return getSupabaseConfig() !== null;
}

/**
 * Restrict post-auth redirects to safe relative paths to prevent open redirects.
 */
export function sanitizeNextPath(raw: string | null | undefined): string {
  if (!raw) return "/new";
  const trimmed = raw.trim();
  if (trimmed.startsWith("/") && !trimmed.startsWith("//") && !trimmed.startsWith("/\\")) {
    return trimmed;
  }
  return "/new";
}
