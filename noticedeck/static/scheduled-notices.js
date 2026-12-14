(() => {
  const input = document.getElementById("schedule-local");
  const utc = document.getElementById("schedule-utc");
  const zone = document.getElementById("schedule-zone");
  const button = document.querySelector("[data-schedule-submit]");
  function localMinute(date) {
    const pad = (n) => String(n).padStart(2, "0");
    return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" +
      pad(date.getDate()) + "T" + pad(date.getHours()) + ":" + pad(date.getMinutes());
  }
  document.querySelectorAll("[data-scheduled-time]").forEach((time) => {
    const date = new Date(time.dateTime);
    if (Number.isFinite(date.valueOf())) {
      time.textContent = date.toLocaleString(undefined, {
        dateStyle: "medium", timeStyle: "short",
      });
    }
  });
  if (!input || !utc) return;
  const saved = input.dataset.scheduledUtc ? new Date(input.dataset.scheduledUtc) : null;
  const validSaved = saved && Number.isFinite(saved.valueOf());
  if (validSaved && !input.value) input.value = localMinute(saved);
  if (zone) zone.textContent = "(" + Intl.DateTimeFormat().resolvedOptions().timeZone + ")";
  function update() {
    utc.value = "";
    input.setCustomValidity("");
    if (button) button.textContent = input.value ? "Schedule notice" : "Publish notice";
    if (!input.value) return;
    const date = validSaved && input.value === localMinute(saved) ? saved : new Date(input.value);
    if (!Number.isFinite(date.valueOf()) || localMinute(date) !== input.value || date <= new Date()) {
      input.setCustomValidity("Choose a valid future date and time.");
      return;
    }
    utc.value = date.toISOString();
  }
  input.addEventListener("input", update);
  input.form.addEventListener("submit", (event) => {
    update();
    if (!input.reportValidity()) event.preventDefault();
  });
  update();
})();
