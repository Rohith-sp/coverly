import * as Sentry from "@sentry/nextjs";

// No-op unless NEXT_PUBLIC_SENTRY_DSN is set. No session replay, no PII.
Sentry.init({
  dsn: process.env.NEXT_PUBLIC_SENTRY_DSN || undefined,
  tracesSampleRate: Number(process.env.NEXT_PUBLIC_SENTRY_TRACES_SAMPLE_RATE ?? 0),
  dataCollection: { userInfo: false },
});

export const onRouterTransitionStart = Sentry.captureRouterTransitionStart;
