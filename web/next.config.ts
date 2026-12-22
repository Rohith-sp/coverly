import type { NextConfig } from "next";
import { withSentryConfig } from "@sentry/nextjs/config";

const rawApiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
let apiOrigin = "http://localhost:8000";
try {
  apiOrigin = new URL(rawApiUrl).origin;
} catch {
  apiOrigin = rawApiUrl.replace(/\/+$/, "");
}

const rawSupabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL?.trim() ?? "";
let supabaseOrigin = "";
if (rawSupabaseUrl) {
  try {
    supabaseOrigin = new URL(rawSupabaseUrl).origin;
  } catch {
    supabaseOrigin = "";
  }
}

const connectSources = ["'self'", apiOrigin, "https://*.supabase.co"];
if (supabaseOrigin && !connectSources.includes(supabaseOrigin)) {
  connectSources.push(supabaseOrigin);
}

const rawSentryDsn = process.env.NEXT_PUBLIC_SENTRY_DSN?.trim() ?? "";
if (rawSentryDsn) {
  try {
    // Ingest host (e.g. o123.ingest.sentry.io) must be allowed in connect-src.
    connectSources.push(new URL(rawSentryDsn).origin);
  } catch {
    // invalid DSN: Sentry stays disabled
  }
}

const isDev = process.env.NODE_ENV !== "production";

const cspDirectives = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: https://i.ytimg.com",
  "font-src 'self'",
  `connect-src ${connectSources.join(" ")}`,
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
];

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: [
          {
            key: "X-Content-Type-Options",
            value: "nosniff",
          },
          {
            key: "X-Frame-Options",
            value: "DENY",
          },
          {
            key: "Referrer-Policy",
            value: "strict-origin-when-cross-origin",
          },
          {
            key: "Permissions-Policy",
            value: "camera=(), microphone=(), geolocation=()",
          },
          {
            key: "Content-Security-Policy",
            value: cspDirectives.join("; "),
          },
        ],
      },
    ];
  },
};

// Source-map upload only runs when SENTRY_AUTH_TOKEN is set; otherwise the build is untouched.
export default withSentryConfig(nextConfig, {
  org: process.env.SENTRY_ORG,
  project: process.env.SENTRY_PROJECT,
  authToken: process.env.SENTRY_AUTH_TOKEN,
  silent: true,
  telemetry: false,
  sourcemaps: { disable: !process.env.SENTRY_AUTH_TOKEN },
});
