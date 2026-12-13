/**
 * Show / hide password: adds an eye button to every password field on the
 * page. Loaded on every page from base/base.html and base/base_front.html.
 */
(function () {
  "use strict";

  function setVisible(input, button, visible) {
    input.type = visible ? "text" : "password";
    button.setAttribute("aria-pressed", String(visible));
    button.setAttribute("aria-label", visible ? "Hide password" : "Show password");
    button.title = visible ? "Hide password" : "Show password";
    button.firstElementChild.className = visible ? "bi bi-eye-slash" : "bi bi-eye";
  }

  function addToggle(input) {
    if (input.dataset.passwordToggle) return;
    input.dataset.passwordToggle = "on";

    const group = document.createElement("div");
    group.className = "input-group";
    input.parentNode.insertBefore(group, input);
    group.appendChild(input);

    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-outline-secondary";
    if (input.id) button.setAttribute("aria-controls", input.id);
    const icon = document.createElement("i");
    icon.setAttribute("aria-hidden", "true");
    button.appendChild(icon);
    group.appendChild(button);
    setVisible(input, button, false);

    button.addEventListener("click", function () {
      setVisible(input, button, input.type === "password");
      input.focus();
    });
  }

  document.querySelectorAll('input[type="password"]').forEach(addToggle);
})();
