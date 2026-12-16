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
  // iOS adds the app name as sender. Use a short non-brand title so it only appears once.
  const title = isTest ? notice.title : (notice.native_title === true ? "New notice" : siteName || "NoticeDeck");
  const tap = !isTest && typeof notice.tap === "string" &&
    /^[1-9][0-9]{0,18}\.[1-9][0-9]{0,10}\.[a-f0-9]{32}\.[a-f0-9]{64}$/.test(notice.tap) ? notice.tap : null;
  event.waitUntil(self.registration.showNotification(title, {
    body: isTest ? "This device can receive NoticeDeck alerts." : notice.title,
    // Site-level branding only. Never use an icon supplied by a notice or deck.
    icon: new URL("/pwa-icons/192.png", self.location.origin).href,
    data: tap ? { url: notice.url, tap } : { url: notice.url },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const path = event.notification.data?.url;
  if (path !== "/" && !/^\/posts\/[1-9][0-9]*$/.test(path || "")) return;
  const openNotice = (async () => {
    const url = new URL(path, self.location.origin).href;
    for (const tab of await self.clients.matchAll({ type: "window", includeUncontrolled: true })) {
      if (tab.url === url) return tab.focus();
    }
    return self.clients.openWindow(url);
  })();
  const tap = event.notification.data?.tap;
  const reportTap = path !== "/" && typeof tap === "string" &&
    /^[1-9][0-9]{0,18}\.[1-9][0-9]{0,10}\.[a-f0-9]{32}\.[a-f0-9]{64}$/.test(tap)
    ? fetch("/push/tap", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: tap }),
        credentials: "omit",
        redirect: "error",
        cache: "no-store",
      }).catch(() => {}) : Promise.resolve();
  event.waitUntil(Promise.all([openNotice, reportTap]));
});
