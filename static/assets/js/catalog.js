/**
 * Product Catalog (templates/inventory/catalog.html): a card opens the modal
 * with the details kept in the <template> next to it. Products with variations
 * open on the main product; the buttons to switch to a variation move into
 * whichever panel is shown, beside its pictures.
 */
(function () {
  "use strict";

  const modalEl = document.getElementById("catalogModal");
  const body = document.getElementById("catalogModalBody");

  function showPanel(id) {
    const switcher = body.querySelector("[data-catalog-switcher]");
    if (!switcher) return;
    body.querySelectorAll("[data-catalog-panel]").forEach((panel) => {
      const shown = panel.dataset.catalogPanel === id;
      panel.classList.toggle("d-none", !shown);
      if (shown) panel.querySelector("[data-catalog-switcher-slot]").append(switcher);
    });
    switcher.querySelectorAll("[data-catalog-variation]").forEach((button) => {
      const active = button.dataset.catalogVariation === id;
      button.classList.toggle("active", active);
      button.setAttribute("aria-pressed", String(active));
    });
  }

  document.querySelectorAll("[data-catalog-item]").forEach((card) => {
    card.addEventListener("click", () => {
      document.getElementById("catalogModalTitle").textContent = card.dataset.name;
      body.replaceChildren(card.parentElement.querySelector("template").content.cloneNode(true));
      showPanel("main");
      body.scrollTop = 0;
      bootstrap.Modal.getOrCreateInstance(modalEl).show();
    });
  });

  body.addEventListener("click", (e) => {
    const variation = e.target.closest("[data-catalog-variation]");
    if (variation) {
      showPanel(variation.dataset.catalogVariation);
      variation.focus({ preventScroll: true }); // moving the buttons drops the focus
      return;
    }
    const thumb = e.target.closest("[data-catalog-thumb]");
    if (!thumb) return;
    const panel = thumb.closest("[data-catalog-panel]") || body;
    panel.querySelector("[data-catalog-main]").src = thumb.dataset.catalogThumb;
    panel.querySelectorAll("[data-catalog-thumb]").forEach((t) => t.classList.toggle("active", t === thumb));
  });
})();
