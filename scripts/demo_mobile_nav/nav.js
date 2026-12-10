(() => {
  const dock = document.querySelector(".demo-mobile-nav");
  const topAlerts = document.querySelector(".alert-help");
  if (!dock || !topAlerts || !window.HTMLDialogElement?.prototype.showModal) return;

  const mobile = matchMedia("(max-width: 640px)");
  const panels = [...dock.querySelectorAll("[aria-haspopup=dialog]")].map((trigger) => ({
    trigger,
    sheet: document.getElementById(trigger.getAttribute("aria-controls")),
  }));
  const alertPanel = topAlerts.querySelector(".alert-popover");
  const slot = document.querySelector(".demo-nav-alert-slot");

  for (const {trigger, sheet} of panels) {
    trigger.addEventListener("click", () => {
      if (sheet.contains(slot)) {
        topAlerts.open = false;
        slot.append(alertPanel);
      }
      sheet.showModal();
    });
    sheet.querySelector(".demo-nav-close").addEventListener("click", () => sheet.close());
    sheet.addEventListener("click", (event) => {
      if (event.target === sheet) sheet.close();
    });
    sheet.addEventListener("close", () => {
      if (sheet.contains(slot)) topAlerts.append(alertPanel);
      if (mobile.matches) trigger.focus({ preventScroll: true });
    });
  }

  mobile.addEventListener("change", () => {
    if (!mobile.matches) {
      for (const {sheet} of panels) {
        if (sheet.open) sheet.close();
      }
    }
  });
  document.body.classList.add("demo-mobile-nav-ready");
})();
