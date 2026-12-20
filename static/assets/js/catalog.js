/**
 * Product Catalog (templates/inventory/catalog.html): a card opens the modal
 * with the details kept in the <template> next to it.
 */
(function () {
  "use strict";

  const modalEl = document.getElementById("catalogModal");
  const body = document.getElementById("catalogModalBody");

  document.querySelectorAll("[data-catalog-item]").forEach((card) => {
    card.addEventListener("click", () => {
      document.getElementById("catalogModalTitle").textContent = card.dataset.name;
      body.replaceChildren(card.parentElement.querySelector("template").content.cloneNode(true));
      body.scrollTop = 0;
      bootstrap.Modal.getOrCreateInstance(modalEl).show();
    });
  });

  body.addEventListener("click", (e) => {
    const thumb = e.target.closest("[data-catalog-thumb]");
    if (!thumb) return;
    body.querySelector("[data-catalog-main]").src = thumb.dataset.catalogThumb;
    body.querySelectorAll("[data-catalog-thumb]").forEach((t) => t.classList.toggle("active", t === thumb));
  });
})();
