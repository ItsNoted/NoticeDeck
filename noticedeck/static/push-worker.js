/* NoticeDeck web push. No offline cache, trackers, or third-party navigation. */
self.addEventListener("push", (event) => {
  let notice;
  try {
    notice = event.data?.json();
  } catch (_) {
    return;
  }
  if (!notice || typeof notice.title !== "string" || typeof notice.url !== "string") return;
  if (notice.url !== "/" && !/^\/posts\/[1-9][0-9]*$/.test(notice.url)) return;
  event.waitUntil(self.registration.showNotification(notice.title, {
    body: notice.url === "/" ? "This device can receive NoticeDeck alerts." : "Open NoticeDeck to read the full update.",
    icon: "/static/pwa-192.png",
    data: { url: notice.url },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const path = event.notification.data?.url;
  if (path !== "/" && !/^\/posts\/[1-9][0-9]*$/.test(path || "")) return;
  event.waitUntil((async () => {
    const url = new URL(path, self.location.origin).href;
    for (const tab of await self.clients.matchAll({ type: "window", includeUncontrolled: true })) {
      if (tab.url === url) return tab.focus();
    }
    return self.clients.openWindow(url);
  })());
});
