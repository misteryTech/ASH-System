/**
 * Opens the once-a-day Low Stock pop-up (templates/inventory/_low_stock_prompt.html)
 * after any other pop-up on the page (e.g. a Django message) has closed,
 * so two windows never stack.
 */
(function () {
  "use strict";

  const prompt = document.querySelector("[data-low-stock-prompt]");
  if (!prompt || !window.bootstrap) return;

  function showWhenFree() {
    const open = document.querySelector(".modal.show, .modal.showing");
    if (open && open !== prompt) {
      open.addEventListener("hidden.bs.modal", showWhenFree, { once: true });
      return;
    }
    bootstrap.Modal.getOrCreateInstance(prompt).show();
  }

  // Let modals.js open its message window first.
  window.addEventListener("load", () => setTimeout(showWhenFree, 400));
})();
