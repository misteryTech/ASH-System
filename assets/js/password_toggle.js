/**
 * Show / hide password: adds an eye button to every password field on the
 * page (login, registration, change password, password requests, add staff).
 * Loaded on every page from partials/scripts.html. Errors still show: the
 * forms display them with d-block (api.js showFieldErrors).
 */
(function () {
  "use strict";

  function setVisible(input, button, visible) {
    input.type = visible ? "text" : "password";
    button.setAttribute("aria-pressed", String(visible));
    button.setAttribute("aria-label", visible ? "Hide password" : "Show password");
    button.title = visible ? "Hide password" : "Show password";
    button.firstElementChild.className = `bi ${visible ? "bi-eye-slash" : "bi-eye"}`;
  }

  function enhance(input) {
    if (input.dataset.passwordToggle) return;
    input.dataset.passwordToggle = "on";

    const group = document.createElement("div");
    group.className = "input-group has-validation password-toggle-group";
    input.parentNode.insertBefore(group, input);
    group.append(input);

    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-outline-secondary password-toggle";
    if (input.id) button.setAttribute("aria-controls", input.id);
    const icon = document.createElement("i");
    icon.setAttribute("aria-hidden", "true");
    button.append(icon);
    group.append(button);
    setVisible(input, button, false);

    button.addEventListener("click", () => {
      const start = input.selectionStart;
      const end = input.selectionEnd;
      setVisible(input, button, input.type === "password");
      input.focus();
      try {
        input.setSelectionRange(start, end); // keep the cursor where it was
      } catch (err) {
        // not supported for this input type
      }
    });

    // Hide it again when the form is reset or submitted, so it isn't left showing.
    if (input.form) {
      input.form.addEventListener("reset", () => setVisible(input, button, false));
      input.form.addEventListener("submit", () => setVisible(input, button, false));
    }
  }

  function enhanceAll(root) {
    root.querySelectorAll('input[type="password"]').forEach(enhance);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => enhanceAll(document));
  } else {
    enhanceAll(document);
  }

  window.PasswordToggle = { enhanceAll };
})();
