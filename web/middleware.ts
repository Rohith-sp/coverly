import { createServerClient } from "@supabase/ssr";
import { NextResponse, type NextRequest } from "next/server";
import { getSupabaseConfig, sanitizeNextPath } from "@/lib/supabase/config";

function redirectWithCookies(url: URL, sourceResponse: NextResponse): NextResponse {
  const response = NextResponse.redirect(url);
  sourceResponse.cookies.getAll().forEach((cookie) => {
    response.cookies.set(cookie);
  });
  return response;
}

export async function middleware(request: NextRequest) {
  const config = getSupabaseConfig();
  if (!config) {
    return NextResponse.next({ request });
  }

  let supabaseResponse = NextResponse.next({ request });

  const supabase = createServerClient(config.url, config.anonKey, {
    cookies: {
      getAll() {
        return request.cookies.getAll();
      },
      setAll(cookiesToSet, headers) {
        cookiesToSet.forEach(({ name, value }) => {
          request.cookies.set(name, value);
        });
        supabaseResponse = NextResponse.next({ request });
        cookiesToSet.forEach(({ name, value, options }) => {
          supabaseResponse.cookies.set(name, value, options);
        });
        Object.entries(headers).forEach(([key, value]) => {
          supabaseResponse.headers.set(key, value);
        });
      },
    },
  });

  const {
    data: { user },
  } = await supabase.auth.getUser();

  const { pathname, search } = request.nextUrl;

  if (
    !user &&
    (pathname === "/plans" || pathname.startsWith("/plans/") || pathname === "/today")
  ) {
    const loginUrl = request.nextUrl.clone();
    loginUrl.pathname = "/login";
    loginUrl.search = "";
    loginUrl.searchParams.set("next", `${pathname}${search}`);
    return redirectWithCookies(loginUrl, supabaseResponse);
  }

  if (user && pathname === "/login" && request.nextUrl.searchParams.get("mode") !== "reset") {
    // Honor ?next= (sanitized) but never bounce back into /login, which would loop.
    const rawNext = sanitizeNextPath(request.nextUrl.searchParams.get("next"));
    const target = rawNext.startsWith("/login") || rawNext.startsWith("/auth/") ? "/new" : rawNext;
    const homeUrl = new URL(target, request.nextUrl.origin);
    return redirectWithCookies(homeUrl, supabaseResponse);
  }

  return supabaseResponse;
}

export const config = {
  matcher: [
    "/((?!_next/static|_next/image|favicon.ico|sw\\.js|manifest\\.webmanifest|.*\\.(?:svg|png|jpg|jpeg|gif|webp)$).*)",
  ],
};
