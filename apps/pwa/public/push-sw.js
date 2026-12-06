/* Web Push handler, imported by the Workbox service worker (shell-only caching).
 * Payloads are end-to-end encrypted to this browser and contain only a short masked
 * summary and a link to the helper page (token in the URL fragment). */
/* eslint-disable no-restricted-globals */
self.addEventListener("push", (event) => {
  let data = {};
  try {
    data = event.data ? event.data.json() : {};
  } catch (e) {
    data = {};
  }
  const link = typeof data.link === "string" && data.link.startsWith(self.location.origin) ? data.link : "/helper";
  event.waitUntil(
    self.registration.showNotification(data.title || "Kural", {
      body: data.body || "",
      data: { link },
      requireInteraction: true,
      tag: "kural-helper",
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const link = (event.notification.data && event.notification.data.link) || "/helper";
  event.waitUntil(self.clients.openWindow(link));
});
