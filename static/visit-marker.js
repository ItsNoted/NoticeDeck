(() => {
  "use strict";

  const feed = document.querySelector("[data-visit-feed]");
  if (!feed) return;

  const visitWindow = 30 * 60 * 1000;
  const sitePath = window.location.pathname.replace(/(?:\/index\.html|\/+?)$/, "") || "/";
  const key = "noticedeck:visits:v1:" + sitePath;

  function validTimestamp(value, now) {
    return Number.isSafeInteger(value) && value > 0 && value <= now;
  }

  function visitCutoff(now) {
    const previewSeconds = Number(feed.dataset.previewCutoffSeconds);
    // The static design preview can opt in to a repeatable example without writing storage.
    if (Number.isSafeInteger(previewSeconds) && previewSeconds > 0) {
      const previewCutoff = now - previewSeconds * 1000;
      return validTimestamp(previewCutoff, now) ? previewCutoff : null;
    }

    try {
      const local = window.localStorage;
      const session = window.sessionStorage;
      const rawLastVisit = local.getItem(key);
      const lastVisit = rawLastVisit === null ? null : Number(rawLastVisit);
      const previous = validTimestamp(lastVisit, now) ? lastVisit : null;

      let active = null;
      try {
        active = JSON.parse(session.getItem(key));
      } catch {
        // A corrupted session starts a fresh visit.
      }
      const sameVisit = active
        && validTimestamp(active.lastActivity, now)
        && now - active.lastActivity < visitWindow
        && (active.cutoff === null || validTimestamp(active.cutoff, active.lastActivity));
      const cutoff = sameVisit ? active.cutoff : previous;
      session.setItem(key, JSON.stringify({ cutoff, lastActivity: now }));
      local.setItem(key, String(now));
      return cutoff;
    } catch {
      // Private-mode/storage errors must never affect reading the public feed.
      return null;
    }
  }

  function renderMarker() {
    const cutoff = visitCutoff(Date.now());
    feed.querySelector(".visit-marker")?.remove();
    if (cutoff === null) return;

    let previousTime = Infinity;
    let foundNewer = false;
    let firstOlder = null;
    for (const post of feed.querySelectorAll("article[data-visit-post]")) {
      const stamp = post.querySelector("time[datetime]");
      const published = stamp ? Date.parse(stamp.dateTime) : NaN;
      if (!Number.isFinite(published)) continue;
      if (published > previousTime) return; // Do not draw a misleading divider on an unsorted feed.
      previousTime = published;
      if (published > cutoff) {
        foundNewer = true;
      } else if (!firstOlder) {
        firstOlder = post;
      }
    }
    if (!foundNewer || !firstOlder) return;

    const marker = document.createElement("p");
    marker.className = "visit-marker";
    marker.textContent = "New since your last visit";
    firstOlder.before(marker);
  }

  renderMarker();
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) renderMarker();
  });
})();
