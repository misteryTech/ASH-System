/**
 * Login: posts to POST /api/auth/login/, stores the tokens and sends the
 * user to ?next= if given, otherwise the home page for their role
 * (applicants go to their profile).
 */
(function () {
  "use strict";

  const form = document.getElementById("loginForm");
  if (!form) return;

  const alertBox = document.getElementById("loginAlert");
  const submitButton = form.querySelector('button[type="submit"]');
  const fields = form.elements;

  // Already logged in? Skip the form.
  const existing = Api.session.get();
  if (existing && existing.access && existing.user) {
    window.location.replace(Api.nextPage() || Api.homeFor(existing.user.role));
    return;
  }

  // Messages from other pages (e.g. /login/?registered=1).
  const NOTICES = {
    registered: ["success", "Registration successful. You can now log in."],
    logged_out: ["info", "You have been signed out."],
    password_changed: ["success", "Password changed. Please log in with your new password."],
    expired: ["warning", "Your session has expired. Please log in again."],
  };
  const params = new URLSearchParams(window.location.search);
  Object.entries(NOTICES).forEach(([key, [type, message]]) => {
    if (params.has(key)) Api.showAlert(alertBox, type, message);
  });

  Api.clearErrorsOnEdit(form);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(alertBox);
    Api.clearFieldErrors(form);

    const email = fields.email.value.trim();
    const password = fields.password.value;
    const errors = {};
    if (!email) errors.email = ["Please enter your email."];
    else if (fields.email.validity.typeMismatch) errors.email = ["Enter a valid email address."];
    if (!password) errors.password = ["Please enter your password."];
    if (Object.keys(errors).length) {
      Api.showFieldErrors(form, errors);
      return;
    }

    const restore = Api.busy(submitButton, "Logging in...");
    const { ok, status, data } = await Api.request("/auth/login/", {
      method: "POST",
      body: { email, password },
    });

    if (ok) {
      Api.session.save(data, fields.remember.checked);
      window.location.replace(Api.nextPage() || Api.homeFor(data.user.role));
      return;
    }

    restore();
    if (status === 401) {
      Api.showAlert(alertBox, "danger", "Incorrect email or password, or the account is deactivated.");
      fields.password.value = "";
      fields.password.focus();
    } else if (status === 400) {
      const unmatched = Api.showFieldErrors(form, data);
      if (unmatched.length) Api.showAlert(alertBox, "danger", unmatched.join(" "));
    } else {
      Api.showAlert(alertBox, "danger", data.detail || `Login failed (HTTP ${status}). Please try again.`);
    }
  });
})();
