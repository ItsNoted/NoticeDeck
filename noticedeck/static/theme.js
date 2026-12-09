(() => {
  "use strict";

  const root = document.documentElement;
  const key = "noticedeck-theme";
  let theme = "dark";
  try {
    if (window.localStorage.getItem(key) === "light") theme = "light";
  } catch {
    // Browsers blocking local storage can still change themes for this visit.
  }

  function applyTheme() {
    root.dataset.theme = theme;
  }

  applyTheme();

  document.addEventListener("DOMContentLoaded", () => {
    const button = document.getElementById("theme-toggle");
    if (!button) return;

    function labelToggle() {
      const label = theme === "dark" ? "Switch to light theme" : "Switch to dark theme";
      button.setAttribute("aria-label", label);
      button.title = label;
    }

    labelToggle();
    button.hidden = false;
    button.addEventListener("click", () => {
      theme = theme === "dark" ? "light" : "dark";
      applyTheme();
      labelToggle();
      try {
        window.localStorage.setItem(key, theme);
      } catch {
        // The theme remains active in this page.
      }
    });
  });
})();
