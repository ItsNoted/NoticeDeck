(() => {
  const wrapper = document.querySelector(".deck-scroll-strip");
  if (!wrapper) return;

  const nav = wrapper.querySelector(".deck-nav-strip");
  const next = wrapper.querySelector(".deck-scroll-next");
  const tabs = [...nav.querySelectorAll("a")];
  const mobile = matchMedia("(max-width: 640px)");
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");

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
