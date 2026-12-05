/* Coverly service worker: Web Push study reminders. Registered as /sw.js?api=<API origin>. */
const API = new URL(self.location.href).searchParams.get("api") || "";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { title: "Coverly", body: event.data ? event.data.text() : "" };
  }
  const actions = data.token
    ? [
        { action: "done", title: "Done" },
        { action: "snooze", title: "Snooze 1h" },
        { action: "skip", title: "Skip" },
      ]
    : [];
  event.waitUntil(
    self.registration.showNotification(data.title || "Coverly", {
      body: data.body || "",
      tag: data.tag,
      icon: "/icon.svg",
      badge: "/icon.svg",
      data: { url: data.url || "/today", token: data.token || null },
      actions,
    }),
  );
});

async function sendAction(action, token) {
  if (!API || !token) return;
  try {
    await fetch(`${API}/push/action`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, token }),
    });
  } catch {
    // Offline: the reminder is simply not acted on.
  }
}

self.addEventListener("notificationclick", (event) => {
  const note = event.notification;
  const data = note.data || {};
  note.close();
  if (event.action === "done" || event.action === "snooze" || event.action === "skip") {
    event.waitUntil(sendAction(event.action, data.token));
    return;
  }
  event.waitUntil(self.clients.openWindow(data.url || "/today"));
});
