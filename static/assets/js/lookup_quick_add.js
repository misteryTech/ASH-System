/**
 * "+ New" buttons for category, brand, manufacturer and supplier
 * (templates/inventory/_lookup_quick_add.html).
 * <button data-lookup-add="brand" data-lookup-target="<select id>"> opens the
 * window; the new record is saved on the server, then added to that dropdown
 * and selected, so whatever is already typed on the page stays.
 * While typing the name, matching records are suggested; clicking one selects
 * it instead of adding a duplicate.
 */
(function () {
  "use strict";

  function csrfToken() {
    const field = document.querySelector('input[name="csrfmiddlewaretoken"]');
    return field ? field.value : "";
  }

  const MAX_SUGGESTIONS = 8;

  // Same idea as normalize_name() on the server: case and extra spaces don't count.
  function normalize(text) {
    return text.trim().replace(/\s+/g, " ").toLowerCase();
  }

  document.querySelectorAll("form[data-lookup-form]").forEach((form) => {
    const kind = form.dataset.lookupForm;
    const modalEl = form.closest(".modal");
    const nameInput = form.elements.namedItem("name");
    const errorBox = form.querySelector("[data-lookup-error]");
    const saveButton = form.querySelector('button[type="submit"]');
    const suggestions = form.querySelector("[data-lookup-suggestions]");
    const existsBox = form.querySelector("[data-lookup-exists]");
    const parentSelect = form.elements.namedItem("parent"); // categories only
    nameInput.autocomplete = "off";
    let targetSelect = null;
    let returnTo = null; // a modal that was open underneath (Receive Stock)

    function showError(text) {
      errorBox.textContent = text;
      errorBox.classList.toggle("d-none", !text);
    }

    function existingOptions() {
      return targetSelect ? [...targetSelect.options].filter((o) => o.value) : [];
    }

    function findExisting() {
      const name = normalize(nameInput.value);
      if (!name) return null;
      // Categories are listed as "Parent / Name"; the same name may exist under another parent.
      const parent = parentSelect && parentSelect.value ? parentSelect.selectedOptions[0].text + " / " : "";
      return existingOptions().find((o) => normalize(o.text) === normalize(parent) + (parent ? " " : "") + name) || null;
    }

    function hideSuggestions() {
      suggestions.classList.add("d-none");
    }

    function checkExisting() {
      const existing = findExisting();
      existsBox.textContent = existing ? `"${existing.text}" already exists. Choose it from the suggestions.` : "";
      existsBox.classList.toggle("d-none", !existing);
      nameInput.classList.toggle("is-invalid", !!existing);
      return existing;
    }

    function suggest() {
      const name = normalize(nameInput.value);
      const matches = name ? existingOptions().filter((o) => normalize(o.text).includes(name)) : [];
      const exact = findExisting();
      matches.sort((a, b) => (b === exact) - (a === exact));
      suggestions.replaceChildren(
        ...matches.slice(0, MAX_SUGGESTIONS).map((option) => {
          const item = document.createElement("button");
          item.type = "button";
          item.className = "list-group-item list-group-item-action d-flex justify-content-between align-items-center py-2";
          const label = document.createElement("span");
          label.textContent = option.text;
          const badge = document.createElement("span");
          badge.className = "badge bg-secondary ms-2";
          badge.textContent = "Already exists";
          item.append(label, badge);
          item.addEventListener("click", () => choose(option.value));
          return item;
        })
      );
      suggestions.classList.toggle("d-none", !matches.length);
    }

    function choose(value) {
      targetSelect.value = value;
      targetSelect.dispatchEvent(new Event("change", { bubbles: true }));
      bootstrap.Modal.getOrCreateInstance(modalEl).hide();
    }

    nameInput.addEventListener("input", () => {
      showError("");
      checkExisting();
      suggest();
    });
    nameInput.addEventListener("focus", suggest);
    nameInput.parentElement.addEventListener("focusout", (e) => {
      if (!nameInput.parentElement.contains(e.relatedTarget)) hideSuggestions();
    });
    if (parentSelect) parentSelect.addEventListener("change", checkExisting);

    // On the document, so buttons in rows added later work too.
    document.addEventListener("click", (e) => {
      const button = e.target.closest(`[data-lookup-add="${kind}"]`);
      if (button) {
        targetSelect = document.getElementById(button.dataset.lookupTarget);
        form.reset();
        showError("");
        checkExisting();
        hideSuggestions();
        returnTo = button.closest(".modal.show");
        const open = () => bootstrap.Modal.getOrCreateInstance(modalEl).show();
        if (returnTo) {
          returnTo.addEventListener("hidden.bs.modal", open, { once: true });
          bootstrap.Modal.getInstance(returnTo).hide();
        } else {
          open();
        }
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
      if (saveButton.disabled) return; // already saving
      if (!nameInput.value.trim()) {
        showError("Enter a name.");
        nameInput.focus();
        return;
      }
      showError("");
      if (checkExisting()) {
        nameInput.focus();
        suggest();
        return;
      }
      saveButton.disabled = true;
      fetch(form.dataset.url, {
        method: "POST",
        body: new FormData(form),
        headers: { "X-CSRFToken": csrfToken(), "X-Requested-With": "XMLHttpRequest" },
        credentials: "same-origin",
      })
        .then((resp) => resp.json().then((data) => ({ ok: resp.ok, data })))
        .then(({ ok, data }) => {
          if (!ok) {
            showError(data.error || "Could not save. Try again.");
            return;
          }
          // A new top-level category can be the parent of the next one.
          if (parentSelect && !parentSelect.value) parentSelect.append(new Option(data.label, data.id));
          if (targetSelect) {
            const selects = new Set([targetSelect, ...document.querySelectorAll(`select[data-lookup-select="${kind}"]`)]);
            selects.forEach((select) => select.append(new Option(data.label, data.id)));
            choose(String(data.id));
          } else {
            bootstrap.Modal.getOrCreateInstance(modalEl).hide();
          }
        })
        .catch(() => showError("Could not reach the server. Try again."))
        .finally(() => {
          saveButton.disabled = false;
        });
    });
  });
})();
