/*
 * Missing Piece service worker: makes the technician and customer apps installable, shows phone
 * notifications (Web Push) in the notification bar even when the app is closed, and keeps the app
 * shell so the installed app opens without a connection (the customer page then shows the last
 * confirmed update and queues what the customer does until the connection is back).
 *
 * API calls are never cached here: the pages decide what to show when offline.
 */
const SHELL = "mp-shell-v1";
const ASSETS = "mp-assets-v1";
const SHELL_FILES = ["/", "/index.html", "/icon-192.png", "/icon-512.png", "/badge-96.png"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(SHELL).then((c) => c.addAll(SHELL_FILES)).catch(() => {}));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(keys.filter((k) => ![SHELL, ASSETS].includes(k)).map((k) => caches.delete(k))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Pages: the network first (always the newest app), the saved shell when offline
  if (req.mode === "navigate") {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches.open(SHELL).then((c) => c.put("/", copy));
          return res;
        })
        .catch(() => caches.match("/").then((r) => r || caches.match("/index.html"))),
    );
    return;
  }

  // Built files have a hash in their name: once saved, they never change
  if (url.pathname.startsWith("/assets/") || /\.(png|svg|woff2?)$/.test(url.pathname)) {
    event.respondWith(
      caches.match(req).then(
        (hit) =>
          hit ||
          fetch(req).then((res) => {
            if (res.ok) {
              const copy = res.clone();
              caches.open(ASSETS).then((c) => c.put(req, copy));
            }
            return res;
          }),
      ),
    );
  }
});

// A push from the server: show it in the phone's notification bar
self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { title: "Missing Piece", body: event.data ? event.data.text() : "" };
  }
  event.waitUntil(show(data));
});

// The open page can ask for a notification too (when push isn't set up on the server)
self.addEventListener("message", (event) => {
  if (event.data?.type === "notify") event.waitUntil(show(event.data));
});

function show({ title = "Missing Piece", body = "", url = "/", tag }) {
  return self.registration.showNotification(title, {
    body,
    tag: tag || undefined,
    renotify: !!tag,
    icon: "/icon-192.png",
    badge: "/badge-96.png",
    vibrate: [120, 60, 120],
    data: { url },
  });
}

// Tapping a notification opens the app on that page (or brings the open app forward)
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const target = new URL(event.notification.data?.url || "/", self.location.origin).href;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
      const same = wins.find((w) => w.url === target) || wins[0];
      if (same) {
        if (same.url !== target && "navigate" in same) same.navigate(target).catch(() => {});
        return same.focus();
      }
      return self.clients.openWindow(target);
    }),
  );
});
