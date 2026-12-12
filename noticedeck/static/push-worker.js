/* NoticeDeck web push. No offline cache, trackers, or third-party navigation. */
// No offline cache or fetch handler: the new display format can activate immediately.
self.addEventListener("install", (event) => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("push", (event) => {
  let notice;
  try {
    notice = event.data?.json();
  } catch (_) {
    return;
  }
  if (!notice || typeof notice.title !== "string" || typeof notice.url !== "string") return;
  if (notice.url !== "/" && !/^\/posts\/[1-9][0-9]*$/.test(notice.url)) return;
  const isTest = notice.url === "/";
  const siteName = typeof notice.site_name === "string" ? notice.site_name.trim() : "";
  // iOS displays the Home Screen app name itself. Only send the notice body there.
  const appleMobile = /\b(iPhone|iPad|iPod)\b/i.test(self.navigator?.userAgent || "");
  const title = isTest ? notice.title : (appleMobile ? "" : siteName || "NoticeDeck");
  event.waitUntil(self.registration.showNotification(title, {
    body: isTest ? "This device can receive NoticeDeck alerts." : notice.title,
    // Site-level branding only. Never use an icon supplied by a notice or deck.
    icon: new URL("/pwa-icons/192.png", self.location.origin).href,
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
