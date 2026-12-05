"use client";

import { useCallback, useEffect, useId, useState } from "react";
import { btn2Cls, btnCls, cardCls, inputCls } from "@/components/ui";
import {
  ApiError,
  connectGoogle,
  disconnectGoogle,
  getIntegrations,
  putPrefs,
  retryGoogleSync,
  testPush,
  type IntegrationsOut,
  type UserPrefs,
} from "@/lib/api";
import {
  currentSubscription,
  disablePush,
  enablePush,
  pushSupported,
} from "@/lib/push";

const GOOGLE_RESULT: Record<string, string> = {
  connected:
    "Google Calendar connected. Your sessions will appear in the “Coverly study” calendar.",
  denied: "Google access was not granted.",
  expired: "That Google sign-in link expired. Try connecting again.",
  scopes:
    "Coverly needs both calendar permissions to sync. Try again and allow both.",
  error: "Could not finish connecting Google Calendar. Try again.",
};

function toTime(minutes: number): string {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}

function fromTime(value: string): number | null {
  const match = /^(\d{2}):(\d{2})$/.exec(value);
  if (!match) return null;
  const n = Number(match[1]) * 60 + Number(match[2]);
  return n >= 0 && n < 1440 ? n : null;
}

function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

function message(err: unknown, fallback: string): string {
  if (err instanceof ApiError) return err.message;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

function Card({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children: React.ReactNode;
}) {
  return (
    <section className={`${cardCls} space-y-5 p-5 sm:p-6`}>
      <div className="space-y-1">
        <h2 className="font-display text-xl font-semibold text-ink">{title}</h2>
        {hint && <p className="text-sm text-ink-3">{hint}</p>}
      </div>
      {children}
    </section>
  );
}

function when(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    weekday: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function IntegrationsSection() {
  const uid = useId();
  const [data, setData] = useState<IntegrationsOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [deleteEvents, setDeleteEvents] = useState(false);
  const [subscribed, setSubscribed] = useState(false);
  const [supported, setSupported] = useState(true);
  const [form, setForm] = useState({
    ws: "18:00",
    we: "22:00",
    qs: "23:00",
    qe: "08:00",
    max: "3",
  });

  const load = useCallback(async (signal?: AbortSignal) => {
    const out = await getIntegrations(signal);
    setData(out);
    setForm({
      ws: toTime(out.prefs.window_start),
      we: toTime(out.prefs.window_end),
      qs: toTime(out.prefs.quiet_start),
      qe: toTime(out.prefs.quiet_end),
      max: String(out.prefs.max_push_per_day),
    });
    const zone = browserZone();
    if (out.prefs.timezone !== zone) {
      // Sessions and quiet hours follow the user's local clock.
      await putPrefs({ ...out.prefs, timezone: zone }, signal);
      setData({ ...out, prefs: { ...out.prefs, timezone: zone } });
    }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial fetch + OAuth result
    load(ctrl.signal).catch((err: unknown) => {
      if (!ctrl.signal.aborted)
        setError(
          message(err, "Could not load calendar and reminder settings."),
        );
    });
    const result = new URLSearchParams(window.location.search).get("google");
    if (result && GOOGLE_RESULT[result]) {
      setNotice(GOOGLE_RESULT[result]);
      window.history.replaceState(null, "", window.location.pathname);
    }
    const ok = pushSupported();
    setSupported(ok);
    if (ok) {
      currentSubscription()
        .then((s) => setSubscribed(s !== null))
        .catch(() => setSubscribed(false));
    }
    return () => ctrl.abort();
  }, [load]);

  async function run(label: string, fn: () => Promise<void>, fallback: string) {
    setBusy(label);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(message(err, fallback));
    } finally {
      setBusy(null);
    }
  }

  const connect = () =>
    run(
      "connect",
      async () => {
        const { url } = await connectGoogle();
        window.location.assign(url);
      },
      "Could not start Google sign-in.",
    );

  const retry = () =>
    run(
      "retry",
      async () => {
        await retryGoogleSync();
        setNotice("Sync queued. It runs in a few seconds.");
        await load();
      },
      "Could not retry the sync.",
    );

  const disconnect = () =>
    run(
      "disconnect",
      async () => {
        await disconnectGoogle(deleteEvents);
        setNotice(
          deleteEvents
            ? "Disconnected and removed Coverly events."
            : "Disconnected.",
        );
        await load();
      },
      "Could not disconnect Google Calendar.",
    );

  const togglePush = (key: string | null) =>
    run(
      "push",
      async () => {
        if (subscribed) {
          await disablePush();
          setSubscribed(false);
        } else {
          const pub = key || process.env.NEXT_PUBLIC_VAPID_PUBLIC_KEY || "";
          if (!pub) throw new Error("Push reminders are not configured.");
          await enablePush(pub);
          setSubscribed(true);
        }
        await load();
      },
      "Could not change reminders.",
    );

  const sendTest = () =>
    run(
      "test",
      async () => {
        await testPush();
        setNotice("Test notification sent.");
      },
      "Could not send a test notification.",
    );

  const ws = fromTime(form.ws);
  const we = fromTime(form.we);
  const qs = fromTime(form.qs);
  const qe = fromTime(form.qe);
  const max = Number(form.max);
  const formBad =
    ws === null ||
    we === null ||
    qs === null ||
    qe === null ||
    ws === we ||
    !Number.isInteger(max) ||
    max < 0 ||
    max > 20;

  const savePrefs = () =>
    run(
      "prefs",
      async () => {
        if (formBad || ws === null || we === null || qs === null || qe === null)
          return;
        const body: UserPrefs = {
          timezone: browserZone(),
          window_start: ws,
          window_end: we,
          quiet_start: qs,
          quiet_end: qe,
          max_push_per_day: max,
        };
        await putPrefs(body);
        setNotice("Saved. Sessions and reminders will be rescheduled.");
        await load();
      },
      "Could not save your study window.",
    );

  if (data === null) {
    return (
      <Card title="Calendar and reminders">
        {error ? (
          <p role="alert" className="text-sm text-bad">
            {error}
          </p>
        ) : (
          <div role="status" className="skeleton h-10 w-56">
            <span className="sr-only">Loading</span>
          </div>
        )}
      </Card>
    );
  }

  const g = data.google;
  const p = data.push;
  const field = "mb-1.5 block text-sm font-semibold text-ink";

  return (
    <div className="space-y-6">
      {(notice || error) && (
        <p
          role={error ? "alert" : "status"}
          className={`text-sm ${error ? "text-bad" : "text-ok"}`}
        >
          {error ?? notice}
        </p>
      )}

      <Card
        title="Study window"
        hint={`Scheduled sessions are placed in this window, around busy times on your calendar. Time zone: ${data.prefs.timezone}.`}
      >
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {(
            [
              ["ws", "Window start"],
              ["we", "Window end"],
              ["qs", "Quiet from"],
              ["qe", "Quiet until"],
            ] as const
          ).map(([k, label]) => (
            <div key={k}>
              <label htmlFor={`${uid}-${k}`} className={field}>
                {label}
              </label>
              <input
                id={`${uid}-${k}`}
                type="time"
                value={form[k]}
                onChange={(e) => setForm({ ...form, [k]: e.target.value })}
                className={inputCls}
              />
            </div>
          ))}
        </div>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <label htmlFor={`${uid}-max`} className={field}>
              Max reminders per day
            </label>
            <input
              id={`${uid}-max`}
              type="number"
              min="0"
              max="20"
              value={form.max}
              onChange={(e) => setForm({ ...form, max: e.target.value })}
              className={`${inputCls} max-w-[7rem]`}
            />
          </div>
          <button
            type="button"
            onClick={() => void savePrefs()}
            disabled={formBad || busy !== null}
            className={btnCls}
          >
            {busy === "prefs" ? "Saving..." : "Save"}
          </button>
        </div>
        {formBad && (
          <p className="text-xs text-bad">
            Use valid times (window start ≠ end) and 0–20 reminders.
          </p>
        )}
        {data.upcoming.length > 0 ? (
          <div className="space-y-2">
            <h3 className="text-sm font-semibold text-ink">Next sessions</h3>
            <ul className="space-y-1.5 text-sm text-ink-2">
              {data.upcoming.map((s) => (
                <li
                  key={s.session_key}
                  className="flex flex-wrap justify-between gap-2"
                >
                  <a
                    href={s.url}
                    target="_blank"
                    rel="noreferrer"
                    className="truncate hover:text-ink"
                  >
                    {s.title}
                  </a>
                  <span className="tabular-nums text-ink-3">
                    {when(s.start_at)}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <p className="text-sm text-ink-3">
            No upcoming sessions. Set a pace on a plan to schedule some.
          </p>
        )}
      </Card>

      <Card
        title="Google Calendar"
        hint="One-way: Coverly writes your sessions to a “Coverly study” calendar and reads busy times from your main calendar."
      >
        {!g.configured ? (
          <p className="text-sm text-ink-2">
            Google Calendar sync is not configured on this server.
          </p>
        ) : !g.connected ? (
          <button
            type="button"
            onClick={() => void connect()}
            disabled={busy !== null}
            className={btnCls}
          >
            {busy === "connect"
              ? "Opening Google..."
              : "Connect Google Calendar"}
          </button>
        ) : (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-sm text-ink-2">
                {g.sync_status === "failed" ? (
                  <span className="font-semibold text-bad">
                    {g.sync_error ?? "calendar sync failed, retry"}
                  </span>
                ) : g.sync_status === "ok" && g.last_sync_at ? (
                  <>Connected. Last synced {when(g.last_sync_at)}.</>
                ) : (
                  <>Connected. First sync in progress.</>
                )}
              </p>
              {g.sync_status === "failed" && (
                <button
                  type="button"
                  onClick={() => void retry()}
                  disabled={busy !== null}
                  className={btn2Cls}
                >
                  {busy === "retry" ? "Retrying..." : "Retry"}
                </button>
              )}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
              <label className="flex cursor-pointer items-center gap-2 text-sm text-ink-2">
                <input
                  type="checkbox"
                  checked={deleteEvents}
                  onChange={(e) => setDeleteEvents(e.target.checked)}
                  className="h-4 w-4 accent-[var(--accent)]"
                />
                Also delete Coverly events
              </label>
              <button
                type="button"
                onClick={() => void disconnect()}
                disabled={busy !== null}
                className={btn2Cls}
              >
                {busy === "disconnect" ? "Disconnecting..." : "Disconnect"}
              </button>
            </div>
          </div>
        )}
      </Card>

      <Card
        title="Reminders"
        hint="A notification 15 minutes before each session, with Done, Snooze 1h and Skip buttons."
      >
        {!p.configured ? (
          <p className="text-sm text-ink-2">
            Push reminders are not configured on this server.
          </p>
        ) : !supported ? (
          <p className="text-sm text-ink-2">
            This browser does not support push notifications.
          </p>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="text-sm text-ink-2">
              {subscribed ? "On for this browser." : "Off for this browser."}{" "}
              <span className="text-ink-3">
                {p.subscriptions} device{p.subscriptions === 1 ? "" : "s"}{" "}
                subscribed.
              </span>
            </p>
            <div className="flex gap-2">
              {subscribed && (
                <button
                  type="button"
                  onClick={() => void sendTest()}
                  disabled={busy !== null}
                  className={btn2Cls}
                >
                  {busy === "test" ? "Sending..." : "Send test"}
                </button>
              )}
              <button
                type="button"
                onClick={() => void togglePush(p.public_key)}
                disabled={busy !== null}
                className={subscribed ? btn2Cls : btnCls}
              >
                {busy === "push"
                  ? "Working..."
                  : subscribed
                    ? "Turn off"
                    : "Turn on"}
              </button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
