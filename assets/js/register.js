/**
 * Applicant registration: posts the form to POST /api/auth/register/.
 * Client-side checks mirror the API's rules for quick feedback; the API is
 * still the authority and its field errors are shown the same way.
 *
 * Used on two pages (templates/partials/registration_form.html):
 *   data-mode="public"  /register/             -> redirects to login afterwards
 *   data-mode="staff"   /applicants/register/  -> stays, ready for the next applicant
 */
(function () {
  "use strict";

  const form = document.getElementById("registerForm");
  if (!form) return;

  const staffMode = form.dataset.mode === "staff";
  if (staffMode) {
    // layout.js sends logged-out visitors to login; applicants don't belong here.
    const current = Api.session.get();
    if (current && current.user && current.user.role === "applicant") {
      window.location.replace(Api.homeFor("applicant"));
      return;
    }
  }

  const alertBox = document.getElementById("registerAlert");
  const submitButton = form.querySelector('button[type="submit"]');
  const fields = form.elements;

  const MINIMUM_AGE = 18;
  const REQUIRED = [
    "first_name", "last_name", "email", "contact_number", "birthdate",
    "sex", "address", "password", "confirm_password",
  ];
  // Yes/No questions; has_esl_experience is optional.
  const REQUIRED_ANSWERS = ["has_bpo_experience", "can_start_soon"];

  // Latest allowed birthdate: today minus 18 years (local date).
  const today = new Date();
  const latestBirthdate = toISODate(
    new Date(today.getFullYear() - MINIMUM_AGE, today.getMonth(), today.getDate())
  );
  fields.birthdate.max = latestBirthdate;

  function toISODate(date) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  }

  function validate() {
    const errors = {};
    const value = (name) => fields[name].value.trim();

    REQUIRED.forEach((name) => {
      if (!value(name)) errors[name] = ["This field is required."];
    });
    REQUIRED_ANSWERS.forEach((name) => {
      if (Api.readYesNo(form, name) === null) errors[name] = ["Please answer this question."];
    });

    if (!errors.email && fields.email.validity.typeMismatch) {
      errors.email = ["Enter a valid email address."];
    }
    if (!errors.contact_number && !/^09\d{9}$/.test(value("contact_number"))) {
      errors.contact_number = ["Enter an 11-digit mobile number starting with 09 (digits only)."];
    }
    if (!errors.birthdate) {
      if (value("birthdate") > toISODate(today)) {
        errors.birthdate = ["Birthdate cannot be in the future."];
      } else if (value("birthdate") > latestBirthdate) {
        errors.birthdate = [`You must be at least ${MINIMUM_AGE} years old to register.`];
      }
    }
    if (!errors.password && fields.password.value.length < 8) {
      errors.password = ["This password is too short. It must contain at least 8 characters."];
    }
    if (!errors.confirm_password && fields.password.value !== fields.confirm_password.value) {
      errors.confirm_password = ["Passwords do not match."];
    }
    if (!fields.terms.checked) {
      errors.terms = ["You must agree before submitting."];
    }
    return errors;
  }

  // Contact number: keep digits only, max 11.
  fields.contact_number.addEventListener("input", () => {
    fields.contact_number.value = fields.contact_number.value.replace(/\D/g, "").slice(0, 11);
  });

  Api.clearErrorsOnEdit(form);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(alertBox);
    Api.clearFieldErrors(form);

    const clientErrors = validate();
    if (Object.keys(clientErrors).length) {
      Api.showFieldErrors(form, clientErrors);
      return;
    }

    const payload = {
      first_name: fields.first_name.value.trim(),
      middle_name: fields.middle_name.value.trim(),
      last_name: fields.last_name.value.trim(),
      email: fields.email.value.trim(),
      contact_number: fields.contact_number.value.trim(),
      birthdate: fields.birthdate.value,
      sex: fields.sex.value,
      address: fields.address.value.trim(),
      has_bpo_experience: Api.readYesNo(form, "has_bpo_experience"),
      has_esl_experience: Api.readYesNo(form, "has_esl_experience"),
      can_start_soon: Api.readYesNo(form, "can_start_soon"),
      password: fields.password.value,
      confirm_password: fields.confirm_password.value,
    };

    const restore = Api.busy(submitButton, "Creating account...");
    const { ok, status, data } = await Api.request("/auth/register/", {
      method: "POST",
      body: payload,
    });

    if (ok) {
      form.reset();
      if (staffMode) {
        restore();
        Api.showAlert(
          alertBox,
          "success",
          `Registered ${data.first_name} ${data.last_name} (${data.email}) as an applicant. They can now log in.`
        );
        alertBox.scrollIntoView({ behavior: "smooth", block: "center" });
        if (window.Notifications) window.Notifications.refresh();
        return;
      }
      Api.showAlert(alertBox, "success", `Account created for ${data.email}. Redirecting you to the login page...`);
      alertBox.scrollIntoView({ behavior: "smooth", block: "center" });
      setTimeout(() => (window.location.href = "/login/?registered=1"), 2500);
      return; // keep the button disabled while redirecting
    }

    restore();
    if (status === 400) {
      const unmatched = Api.showFieldErrors(form, data);
      Api.showAlert(alertBox, "danger", unmatched.length ? unmatched.join(" ") : "Please correct the highlighted fields.");
    } else {
      Api.showAlert(alertBox, "danger", data.detail || `Registration failed (HTTP ${status}). Please try again.`);
    }
  });
})();
