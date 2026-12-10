(() => {
  const nav = document.querySelector(".deck-nav-strip");
  if (!nav) return;

  const tabs = [...nav.querySelectorAll("a")];
  const mobile = matchMedia("(max-width: 640px)");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const wrapper = document.createElement("div");
  const next = document.createElement("button");

  wrapper.className = "demo-deck-strip";
  nav.id = "demo-deck-tabs";
  next.className = "demo-deck-next";
  next.type = "button";
  next.hidden = true;
  next.setAttribute("aria-controls", nav.id);
  next.setAttribute("aria-label", "Show more decks");
  next.innerHTML = '<svg class="demo-deck-next-icon" viewBox="0 0 16 16" fill="none" aria-hidden="true" focusable="false"><path d="m6 3.5 4.5 4.5L6 12.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  // The main app script may already have revealed the selected deck.
  const selectedPosition = nav.scrollLeft;
  nav.before(wrapper);
  wrapper.append(nav, next);
  nav.scrollLeft = selectedPosition;

  function updateCue() {
    const show = mobile.matches && nav.scrollWidth - nav.clientWidth - nav.scrollLeft > 1;
    if (!show && document.activeElement === next) {
      const strip = nav.getBoundingClientRect();
      const lastVisible = tabs.findLast((tab) => {
        const bounds = tab.getBoundingClientRect();
        return bounds.left >= strip.left - 1 && bounds.right <= strip.right + 1;
      });
      (lastVisible || tabs.at(-1))?.focus({ preventScroll: true });
    }
    next.hidden = !show;
  }

  next.addEventListener("click", () => {
    const strip = nav.getBoundingClientRect();
    const icon = next.firstElementChild.getBoundingClientRect();
    const edge = Math.min(strip.right, icon.left - 3);
    const tab = tabs.find((item) => item.getBoundingClientRect().right > edge + 1);
    if (!tab) return;
    const bounds = tab.getBoundingClientRect();
    nav.scrollBy({
      left: Math.max(bounds.left - strip.left, bounds.right - edge, 1),
      behavior: reducedMotion.matches ? "instant" : "smooth",
    });
  });

  nav.addEventListener("scroll", updateCue, { passive: true });
  mobile.addEventListener("change", updateCue);
  const observer = new ResizeObserver(updateCue);
  observer.observe(nav);
  tabs.forEach((tab) => observer.observe(tab));
  updateCue();
})();
