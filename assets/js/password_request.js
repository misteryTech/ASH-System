/**
 * Logged-out password requests:
 *   /password-request/         POST /api/password-requests/public/
 *   /password-request/status/  POST /api/password-requests/public/status/
 * The submit response is deliberately the same whether or not the details
 * match an account, so this page shows the server's message as-is.
 */
(function () {
  "use strict";

  function formatDateTime(value) {
    return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  }

  function throttledMessage(data) {
    return data.detail || "Too many attempts. Please wait a while and try again.";
  }

  // ------------------------------------------------------------ submit page

  const requestForm = document.getElementById("publicRequestForm");
  if (requestForm) {
    const alertBox = document.getElementById("publicRequestAlert");
    const fields = requestForm.elements;
    Api.clearErrorsOnEdit(requestForm);
    fields.contact_number.addEventListener("input", () => {
      fields.contact_number.value = fields.contact_number.value.replace(/\D/g, "").slice(0, 11);
    });

    requestForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      Api.hideAlert(alertBox);
      Api.clearFieldErrors(requestForm);

      const errors = {};
      ["email", "birthdate", "contact_number", "new_password", "confirm_password"].forEach((name) => {
        if (!fields[name].value.trim()) errors[name] = ["This field is required."];
      });
      if (!errors.email && fields.email.validity.typeMismatch) errors.email = ["Enter a valid email address."];
      if (!errors.contact_number && !/^09\d{9}$/.test(fields.contact_number.value)) {
        errors.contact_number = ["Enter an 11-digit mobile number starting with 09 (digits only)."];
      }
      if (!errors.new_password && fields.new_password.value.length < 8) {
        errors.new_password = ["This password is too short. It must contain at least 8 characters."];
      }
      if (!errors.confirm_password && fields.new_password.value !== fields.confirm_password.value) {
        errors.confirm_password = ["Passwords do not match."];
      }
      if (Object.keys(errors).length) {
        Api.showFieldErrors(requestForm, errors);
        return;
      }

      const email = fields.email.value.trim();
      const restore = Api.busy(requestForm.querySelector('button[type="submit"]'), "Submitting...");
      const { ok, status, data } = await Api.request("/password-requests/public/", {
        method: "POST",
        body: {
          email,
          birthdate: fields.birthdate.value,
          contact_number: fields.contact_number.value,
          new_password: fields.new_password.value,
          confirm_password: fields.confirm_password.value,
          reason: fields.reason.value.trim(),
        },
      });
      restore();

      if (ok) {
        requestForm.reset();
        requestForm.classList.add("d-none");
        document.getElementById("publicRequestMessage").textContent = data.detail;
        document.getElementById("publicRequestReference").textContent = data.reference_code;
        document.getElementById("publicRequestStatusLink").href =
          `/password-request/status/?${new URLSearchParams({ email, code: data.reference_code })}`;
        document.getElementById("publicRequestDone").classList.remove("d-none");
      } else if (status === 400) {
        const unmatched = Api.showFieldErrors(requestForm, data);
        Api.showAlert(alertBox, "danger", unmatched.length ? unmatched.join(" ") : "Please correct the highlighted fields.");
      } else if (status === 429) {
        Api.showAlert(alertBox, "warning", throttledMessage(data));
      } else {
        Api.showAlert(alertBox, "danger", data.detail || `Could not submit the request (HTTP ${status}).`);
      }
    });
  }

  // ------------------------------------------------------------ status page

  const statusForm = document.getElementById("statusForm");
  if (statusForm) {
    const alertBox = document.getElementById("statusAlert");
    const result = document.getElementById("statusResult");
    const fields = statusForm.elements;
    const MESSAGES = {
      pending: "Your request is waiting for HR or an admin to review it.",
      approved: "Your request was approved. Log in with the new password you chose.",
      rejected: "Your request was rejected. Your old password still works.",
      cancelled: "This request was cancelled.",
      expired: "This request expired before it was reviewed. You can submit a new one.",
    };

    Api.clearErrorsOnEdit(statusForm);

    async function lookup() {
      Api.hideAlert(alertBox);
      Api.clearFieldErrors(statusForm);
      result.classList.add("d-none");

      const errors = {};
      if (!fields.email.value.trim()) errors.email = ["This field is required."];
      else if (fields.email.validity.typeMismatch) errors.email = ["Enter a valid email address."];
      if (!fields.reference_code.value.trim()) errors.reference_code = ["This field is required."];
      if (Object.keys(errors).length) {
        Api.showFieldErrors(statusForm, errors);
        return;
      }

      const restore = Api.busy(statusForm.querySelector('button[type="submit"]'), "Checking...");
      const { ok, status, data } = await Api.request("/password-requests/public/status/", {
        method: "POST",
        body: { email: fields.email.value.trim(), reference_code: fields.reference_code.value.trim() },
      });
      restore();

      if (ok) {
        document.getElementById("statusReference").textContent = data.reference_code;
        const badge = document.getElementById("statusBadge");
        badge.className = `badge ${Api.REQUEST_STATUS_BADGES[data.status] || "bg-secondary"}`;
        badge.textContent = data.status_label;
        document.getElementById("statusMessage").textContent = MESSAGES[data.status] || "";
        const dates = [`Submitted ${formatDateTime(data.created_at)}`];
        if (data.status === "pending") dates.push(`expires ${formatDateTime(data.expires_at)}`);
        if (data.reviewed_at) dates.push(`updated ${formatDateTime(data.reviewed_at)}`);
        document.getElementById("statusDates").textContent = dates.join(" · ");
        const note = document.getElementById("statusNote");
        note.textContent = data.review_note ? `Note: ${data.review_note}` : "";
        note.classList.toggle("d-none", !data.review_note);
        result.classList.remove("d-none");
      } else if (status === 404 || status === 400) {
        const unmatched = status === 400 ? Api.showFieldErrors(statusForm, data) : [data.detail];
        if (unmatched.length) Api.showAlert(alertBox, "warning", unmatched.join(" "));
      } else if (status === 429) {
        Api.showAlert(alertBox, "warning", throttledMessage(data));
      } else {
        Api.showAlert(alertBox, "danger", data.detail || `Could not check the status (HTTP ${status}).`);
      }
    }

    statusForm.addEventListener("submit", (event) => {
      event.preventDefault();
      lookup();
    });

    // Arriving from the submit page: fill in and look up straight away.
    const params = new URLSearchParams(window.location.search);
    if (params.get("email") && params.get("code")) {
      fields.email.value = params.get("email");
      fields.reference_code.value = params.get("code");
      window.history.replaceState(null, "", window.location.pathname); // keep the email out of history
      lookup();
    }
  }
})();
