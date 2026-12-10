(() => {
  for (const nav of document.querySelectorAll(".deck-nav-strip")) {
    if (nav.scrollWidth <= nav.clientWidth) continue;

    const selected = nav.querySelector('[aria-current="page"]');
    if (!selected) continue;

    // Reveal the selected deck without scrolling the page or stealing focus.
    const strip = nav.getBoundingClientRect();
    const tab = selected.getBoundingClientRect();
    if (tab.right > strip.right) nav.scrollLeft += tab.right - strip.right;
    else if (tab.left < strip.left) nav.scrollLeft += tab.left - strip.left;
  }
})();
