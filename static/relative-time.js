(() => {
  "use strict";

  const entries = [...document.querySelectorAll("time[data-relative-time]")]
    .map((element) => {
      const age = Number(element.dataset.previewAge);
      const date = Number.isFinite(age) ? new Date(Date.now() - age * 1000) : new Date(element.dateTime);
      element.dateTime = date.toISOString();
      return { element, date };
    })
    .filter(({ date }) => Number.isFinite(date.getTime()));
  if (!entries.length) return;

  const relative = new Intl.RelativeTimeFormat("en", { numeric: "always" });
  const absolute = new Intl.DateTimeFormat(undefined, { dateStyle: "long", timeStyle: "short" });

  for (const { element, date } of entries) {
    element.title = absolute.format(date);
  }

  function refresh() {
    const now = Date.now();
    for (const { element, date } of entries) {
      const seconds = Math.max(0, Math.floor((now - date.getTime()) / 1000));
      let unit = "second";
      let count = seconds;
      if (seconds >= 86400) {
        unit = "day";
        count = Math.floor(seconds / 86400);
      } else if (seconds >= 3600) {
        unit = "hour";
        count = Math.floor(seconds / 3600);
      } else if (seconds >= 60) {
        unit = "minute";
        count = Math.floor(seconds / 60);
      }

      const label = relative.format(-count, unit);
      if (element.textContent !== label) element.textContent = label;
    }
  }

  refresh();
  const interval = window.setInterval(refresh, 1000);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) refresh();
  });
  window.addEventListener("pagehide", (event) => {
    if (!event.persisted) window.clearInterval(interval);
  });
})();
