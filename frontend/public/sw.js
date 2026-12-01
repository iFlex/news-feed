// Newsfeed service worker: makes the app installable and shows push notifications.
// It deliberately doesn't cache anything; the app always loads fresh from the server.

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch {
    data = { title: "Newsfeed", body: event.data ? event.data.text() : "" };
  }
  event.waitUntil(
    self.registration.showNotification(data.title || "Newsfeed", {
      body: data.body || "",
      icon: data.icon || "/icon-192.png",
      badge: "/icon-192.png",
      tag: data.tag,
      data: { url: data.url || "/alerts" },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = (event.notification.data && event.notification.data.url) || "/alerts";
  event.waitUntil(
    (async () => {
      // In-app links reuse an open window; article links open in a new one.
      if (url.startsWith("/")) {
        const windows = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
        for (const client of windows) {
          if ("focus" in client) {
            try {
              await client.navigate(url);
            } catch {
              /* cross-origin or not navigable */
            }
            return client.focus();
          }
        }
      }
      return self.clients.openWindow(url);
    })(),
  );
});
