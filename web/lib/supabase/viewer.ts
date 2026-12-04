import { cache } from "react";
import { isSupabaseAuthConfigured } from "./config";
import { createSupabaseServerClient } from "./server";

export interface Viewer {
  authConfigured: boolean;
  signedIn: boolean;
  email: string | null;
}

/**
 * Per-request viewer. getClaims() verifies the JWT locally (no auth-server round trip for
 * asymmetric keys) and React cache() dedupes it between layout and pages.
 */
export const getViewer = cache(async (): Promise<Viewer> => {
  const authConfigured = isSupabaseAuthConfigured();
  if (!authConfigured) {
    return { authConfigured, signedIn: true, email: null };
  }
  try {
    const supabase = await createSupabaseServerClient();
    const { data } = await supabase.auth.getClaims();
    const claims = data?.claims;
    const email = typeof claims?.email === "string" ? claims.email : null;
    return { authConfigured, signedIn: Boolean(claims?.sub), email };
  } catch {
    return { authConfigured, signedIn: false, email: null };
  }
});
