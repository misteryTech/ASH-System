/**
 * "+ New location" buttons (templates/inventory/_location_quick_add.html).
 * A button with data-location-add="<select id>" opens the window; the new
 * location is saved on the server, added to every location dropdown on the
 * page and selected in the one the button belongs to.
 */
(function () {
  "use strict";

  const modalEl = document.getElementById("locationQuickAddModal");
  const form = document.getElementById("locationQuickAddForm");
  if (!modalEl || !form) return;

  const nameInput = document.getElementById("lqa-name");
  const areaInput = document.getElementById("lqa-area");
  const errorBox = document.getElementById("lqa-error");
  const saveButton = document.getElementById("lqa-save");
  let targetSelect = null;
  let returnTo = null; // a modal that was open underneath (Receive Stock)

  function csrfToken() {
    const field = document.querySelector('input[name="csrfmiddlewaretoken"]');
    if (field) return field.value;
    const match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function showError(text) {
    errorBox.textContent = text;
    errorBox.classList.toggle("d-none", !text);
  }

  document.addEventListener("click", (e) => {
    const button = e.target.closest("[data-location-add]");
    if (!button) return;
    e.preventDefault();
    targetSelect = document.getElementById(button.dataset.locationAdd);
    nameInput.value = "";
    areaInput.value = "";
    showError("");
    const parentModal = button.closest(".modal.show");
    returnTo = parentModal || null;
    const open = () => bootstrap.Modal.getOrCreateInstance(modalEl).show();
    if (parentModal) {
      parentModal.addEventListener("hidden.bs.modal", open, { once: true });
      bootstrap.Modal.getInstance(parentModal).hide();
    } else {
      open();
    }
  });

  modalEl.addEventListener("shown.bs.modal", () => nameInput.focus());
  modalEl.addEventListener("hidden.bs.modal", () => {
    if (returnTo) {
      bootstrap.Modal.getOrCreateInstance(returnTo).show();
      returnTo = null;
    }
  });

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!nameInput.value.trim()) {
      showError("Enter the location, e.g. Shelf A-1.");
      nameInput.focus();
      return;
    }
    saveButton.disabled = true;
    const body = new FormData();
    body.append("name", nameInput.value.trim());
    body.append("area", areaInput.value.trim());
    fetch(form.dataset.url, {
      method: "POST",
      body,
      headers: { "X-CSRFToken": csrfToken(), "X-Requested-With": "XMLHttpRequest" },
      credentials: "same-origin",
    })
      .then((resp) => resp.json().then((data) => ({ ok: resp.ok, data })))
      .then(({ ok, data }) => {
        if (!ok) {
          showError(data.error || "Could not add the location.");
          return;
        }
        document.querySelectorAll("select[data-location-select]").forEach((select) => {
          select.append(new Option(data.label, data.id));
        });
        if (targetSelect) {
          targetSelect.value = String(data.id);
          targetSelect.dispatchEvent(new Event("change"));
        }
        bootstrap.Modal.getOrCreateInstance(modalEl).hide();
      })
      .catch(() => showError("Could not reach the server. Try again."))
      .finally(() => {
        saveButton.disabled = false;
      });
  });
})();
