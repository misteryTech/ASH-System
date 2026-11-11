/**
 * My Profile: shows the logged-in user from GET /api/auth/me/, saves edits
 * with PATCH /api/auth/me/ and changes the password with
 * POST /api/auth/change-password/.
 */
(function () {
  "use strict";

  if (!Api.requireLogin()) return;

  const EDITABLE = ["first_name", "middle_name", "last_name", "contact_number", "birthdate", "sex", "address"];
  const YES_NO = ["has_bpo_experience", "has_esl_experience", "can_start_soon"];
  const REQUIRED = ["first_name", "last_name", "contact_number", "birthdate", "sex", "address"];
  const SEX_LABELS = { male: "Male", female: "Female" };
  const MINIMUM_AGE = 18;

  const loading = document.getElementById("profileLoading");
  const loadError = document.getElementById("profileError");
  const section = document.getElementById("profileSection");
  const profileForm = document.getElementById("profileForm");
  const editAlert = document.getElementById("editAlert");
  const passwordForm = document.getElementById("passwordForm");
  const passwordAlert = document.getElementById("passwordAlert");

  // Sign Out and the header are handled by layout.js.

  // ------------------------------------------------------------ formatting

  function toISODate(date) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  }

  function parseISODate(iso) {
    const [y, m, d] = iso.split("-").map(Number);
    return new Date(y, m - 1, d); // local date, no timezone shift
  }

  function formatDate(date) {
    return date.toLocaleDateString(undefined, { year: "numeric", month: "long", day: "numeric" });
  }

  function ageOn(birth, today = new Date()) {
    const hadBirthday =
      today.getMonth() > birth.getMonth() ||
      (today.getMonth() === birth.getMonth() && today.getDate() >= birth.getDate());
    return today.getFullYear() - birth.getFullYear() - (hadBirthday ? 0 : 1);
  }

  function yesNoLabel(answer) {
    return answer === true ? "Yes" : answer === false ? "No" : "Not answered";
  }

  function view(user) {
    const birth = user.birthdate ? parseISODate(user.birthdate) : null;
    return {
      initials: ((user.first_name[0] || "") + (user.last_name[0] || "")).toUpperCase() || user.email[0].toUpperCase(),
      full_name: [user.first_name, user.middle_name, user.last_name].filter(Boolean).join(" "),
      short_name: `${user.first_name.charAt(0)}. ${user.last_name}`,
      role_label: user.position
        ? `${user.position.name} (${Api.ROLE_LABELS[user.role] || user.role} access)`
        : Api.ROLE_LABELS[user.role] || user.role,
      email: user.email,
      contact_number: user.contact_number || "—",
      birthdate_display: birth ? `${formatDate(birth)} (${ageOn(birth)} years old)` : "—",
      sex_label: SEX_LABELS[user.sex] || "—",
      ...Object.fromEntries(YES_NO.map((name) => [`${name}_label`, yesNoLabel(user[name])])),
      address: user.address || "—",
      member_since: formatDate(new Date(user.date_joined)),
      updated_display: new Date(user.updated_at).toLocaleString(),
    };
  }

  // ------------------------------------------------------------ rendering

  function render(user) {
    const values = view(user);
    document.querySelectorAll("[data-bind]").forEach((el) => {
      if (el.dataset.bind === "status_badge") {
        el.textContent = user.is_active ? "Active" : "Inactive";
        el.className = `badge mt-1 ${user.is_active ? "bg-success" : "bg-secondary"}`;
      } else {
        el.textContent = values[el.dataset.bind] ?? "";
      }
    });
    document.querySelectorAll("[data-bind-value]").forEach((el) => {
      el.value = user[el.dataset.bindValue] ?? "";
    });
    Layout.renderUser(user);

    // Profile picture: card, Edit Profile preview, Remove button, Overview tip.
    Layout.fillAvatar(document.querySelector(".profile-card [data-bind=initials]"), user);
    Layout.fillAvatar(document.getElementById("picturePreview"), user);
    document.getElementById("pictureRemove").classList.toggle("d-none", !user.profile_picture_url);
    document.getElementById("pictureTip").classList.toggle("d-none", Boolean(user.profile_picture_url));

    // Keep the stored summary in sync (e.g. after a name or picture change).
    Api.session.save({ user: Layout.sessionUser(user) });
  }

  function fillForm(user) {
    EDITABLE.forEach((name) => (profileForm.elements[name].value = user[name] ?? ""));
    YES_NO.forEach((name) => Api.setYesNo(profileForm, name, user[name]));
    Api.clearFieldErrors(profileForm);
  }

  function sessionExpired() {
    Api.session.clear();
    Api.goToLogin("expired", "/profile/");
  }

  async function load() {
    const { ok, status, data } = await Api.request("/auth/me/", { auth: true });
    if (status === 401) return sessionExpired();

    loading.classList.add("d-none");
    if (!ok) {
      Api.showAlert(loadError, "danger", data.detail || `Could not load your profile (HTTP ${status}).`);
      return;
    }
    render(data);
    fillForm(data);
    section.classList.remove("d-none");
  }

  // ------------------------------------------------------------ profile picture

  const PICTURE_TYPES = ["image/jpeg", "image/png", "image/webp"];
  const PICTURE_MAX_BYTES = 2 * 1024 * 1024;
  const pictureInput = document.getElementById("pictureInput");
  const pictureUpload = document.getElementById("pictureUpload");
  const pictureRemove = document.getElementById("pictureRemove");
  const pictureAlert = document.getElementById("pictureAlert");

  pictureUpload.addEventListener("click", () => pictureInput.click());

  pictureInput.addEventListener("change", async () => {
    const file = pictureInput.files[0];
    pictureInput.value = ""; // allow choosing the same file again
    if (!file) return;
    Api.hideAlert(pictureAlert);
    if (!PICTURE_TYPES.includes(file.type)) {
      Api.showAlert(pictureAlert, "danger", "Upload a JPG, PNG or WEBP image.");
      return;
    }
    if (file.size > PICTURE_MAX_BYTES) {
      Api.showAlert(pictureAlert, "danger", "The picture must be 2 MB or smaller.");
      return;
    }

    const form = new FormData();
    form.append("picture", file);
    const restore = Api.busy(pictureUpload, "Uploading...");
    const { ok, status, data } = await Api.request("/auth/me/picture/", { method: "POST", body: form, auth: true });
    restore();
    if (status === 401) return sessionExpired();
    if (ok) {
      render(data);
      Api.showAlert(pictureAlert, "success", "Profile picture updated.");
    } else {
      Api.showAlert(pictureAlert, "danger", [].concat(data.picture || data.detail || `Upload failed (HTTP ${status}).`).join(" "));
    }
  });

  pictureRemove.addEventListener("click", async () => {
    if (!window.confirm("Remove your profile picture?")) return;
    Api.hideAlert(pictureAlert);
    const restore = Api.busy(pictureRemove, "Removing...");
    const { ok, status, data } = await Api.request("/auth/me/picture/", { method: "DELETE", auth: true });
    restore();
    if (status === 401) return sessionExpired();
    if (ok) {
      render(data);
      Api.showAlert(pictureAlert, "info", "Profile picture removed.");
    } else {
      Api.showAlert(pictureAlert, "danger", data.detail || `Could not remove the picture (HTTP ${status}).`);
    }
  });

  // Overview tip: jump to Edit Profile and open the file picker (same click, so browsers allow it).
  document.getElementById("pictureTipButton").addEventListener("click", () => {
    bootstrap.Tab.getOrCreateInstance(document.querySelector('[data-bs-target="#profile-edit"]')).show();
    pictureInput.click();
  });

  // ------------------------------------------------------------ edit profile

  const today = new Date();
  const latestBirthdate = toISODate(new Date(today.getFullYear() - MINIMUM_AGE, today.getMonth(), today.getDate()));
  profileForm.elements.birthdate.max = latestBirthdate;

  profileForm.elements.contact_number.addEventListener("input", (event) => {
    event.target.value = event.target.value.replace(/\D/g, "").slice(0, 11);
  });
  Api.clearErrorsOnEdit(profileForm);

  function validateProfile() {
    const fields = profileForm.elements;
    const errors = {};
    REQUIRED.forEach((name) => {
      if (!fields[name].value.trim()) errors[name] = ["This field is required."];
    });
    if (!errors.contact_number && !/^09\d{9}$/.test(fields.contact_number.value.trim())) {
      errors.contact_number = ["Enter an 11-digit mobile number starting with 09 (digits only)."];
    }
    if (!errors.birthdate && fields.birthdate.value > latestBirthdate) {
      errors.birthdate =
        fields.birthdate.value > toISODate(today)
          ? ["Birthdate cannot be in the future."]
          : [`You must be at least ${MINIMUM_AGE} years old.`];
    }
    return errors;
  }

  profileForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(editAlert);
    Api.clearFieldErrors(profileForm);

    const errors = validateProfile();
    if (Object.keys(errors).length) {
      Api.showFieldErrors(profileForm, errors);
      return;
    }

    const body = {};
    EDITABLE.forEach((name) => (body[name] = profileForm.elements[name].value.trim()));
    YES_NO.forEach((name) => (body[name] = Api.readYesNo(profileForm, name)));

    const restore = Api.busy(profileForm.querySelector('button[type="submit"]'), "Saving...");
    const { ok, status, data } = await Api.request("/auth/me/", { method: "PATCH", body, auth: true });
    restore();

    if (status === 401) return sessionExpired();
    if (ok) {
      render(data);
      fillForm(data);
      Api.showAlert(editAlert, "success", "Your profile has been updated.");
    } else if (status === 400) {
      const unmatched = Api.showFieldErrors(profileForm, data);
      Api.showAlert(editAlert, "danger", unmatched.length ? unmatched.join(" ") : "Please correct the highlighted fields.");
    } else {
      Api.showAlert(editAlert, "danger", data.detail || `Could not save changes (HTTP ${status}).`);
    }
  });

  // ------------------------------------------------------------ change password

  Api.clearErrorsOnEdit(passwordForm);

  passwordForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(passwordAlert);
    Api.clearFieldErrors(passwordForm);

    const fields = passwordForm.elements;
    const errors = {};
    ["current_password", "new_password", "confirm_password"].forEach((name) => {
      if (!fields[name].value) errors[name] = ["This field is required."];
    });
    if (!errors.new_password && fields.new_password.value.length < 8) {
      errors.new_password = ["This password is too short. It must contain at least 8 characters."];
    }
    if (!errors.confirm_password && fields.new_password.value !== fields.confirm_password.value) {
      errors.confirm_password = ["Passwords do not match."];
    }
    if (Object.keys(errors).length) {
      Api.showFieldErrors(passwordForm, errors);
      return;
    }

    const restore = Api.busy(passwordForm.querySelector('button[type="submit"]'), "Changing...");
    const { ok, status, data } = await Api.request("/auth/change-password/", {
      method: "POST",
      auth: true,
      body: {
        current_password: fields.current_password.value,
        new_password: fields.new_password.value,
        confirm_password: fields.confirm_password.value,
      },
    });

    if (ok) {
      // The API signed out every session; log in again with the new password.
      Api.session.clear();
      Api.goToLogin("password_changed");
      return;
    }

    restore();
    if (status === 401) return sessionExpired();
    if (status === 400) {
      const unmatched = Api.showFieldErrors(passwordForm, data);
      if (unmatched.length) Api.showAlert(passwordAlert, "danger", unmatched.join(" "));
    } else {
      Api.showAlert(passwordAlert, "danger", data.detail || `Could not change password (HTTP ${status}).`);
    }
  });

  // ------------------------------------------------------------ request password change
  // (tab hidden from admins by layout.js; the API also refuses them)

  const requestForm = document.getElementById("requestForm");
  const requestAlert = document.getElementById("requestAlert");
  const requestStatusBox = document.getElementById("requestStatusBox");
  const cancelRequestButton = document.getElementById("cancelRequestButton");
  const requestPendingNote = document.getElementById("requestPendingNote");
  let latestRequest = null;

  function formatDateTime(value) {
    return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  }

  function renderRequest(request) {
    latestRequest = request;
    const pending = Boolean(request && request.status === "pending");
    requestForm.classList.toggle("d-none", pending);
    requestPendingNote.classList.toggle("d-none", !pending);
    cancelRequestButton.classList.toggle("d-none", !pending);
    requestStatusBox.classList.toggle("d-none", !request);
    if (!request) return;

    document.getElementById("requestReference").textContent = request.reference_code;
    const badge = document.getElementById("requestStatusBadge");
    badge.className = `badge ms-1 ${Api.REQUEST_STATUS_BADGES[request.status] || "bg-secondary"}`;
    badge.textContent = request.status_label;

    const details = [`Submitted ${formatDateTime(request.created_at)}`];
    if (pending) details.push(`expires ${formatDateTime(request.expires_at)} if not reviewed`);
    if (request.reviewed_at) {
      details.push(`${request.status_label.toLowerCase()} ${formatDateTime(request.reviewed_at)}` +
        (request.reviewed_by_name ? ` by ${request.reviewed_by_name}` : ""));
    }
    document.getElementById("requestDetails").textContent = details.join(" · ");

    const note = document.getElementById("requestNote");
    note.textContent = request.review_note ? `Note: ${request.review_note}` : "";
    note.classList.toggle("d-none", !request.review_note);
  }

  async function loadMyRequest() {
    const { ok, status, data } = await Api.request("/password-requests/mine/?page_size=1", { auth: true });
    if (status === 401) return sessionExpired();
    if (ok) renderRequest(data.results[0] || null);
  }

  Api.clearErrorsOnEdit(requestForm);

  requestForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(requestAlert);
    Api.clearFieldErrors(requestForm);

    const fields = requestForm.elements;
    const errors = {};
    if (!fields.new_password.value) errors.new_password = ["This field is required."];
    else if (fields.new_password.value.length < 8) {
      errors.new_password = ["This password is too short. It must contain at least 8 characters."];
    }
    if (!fields.confirm_password.value) errors.confirm_password = ["This field is required."];
    else if (fields.new_password.value !== fields.confirm_password.value) {
      errors.confirm_password = ["Passwords do not match."];
    }
    if (Object.keys(errors).length) {
      Api.showFieldErrors(requestForm, errors);
      return;
    }

    const restore = Api.busy(requestForm.querySelector('button[type="submit"]'), "Submitting...");
    const { ok, status, data } = await Api.request("/password-requests/", {
      method: "POST",
      auth: true,
      body: {
        new_password: fields.new_password.value,
        confirm_password: fields.confirm_password.value,
        reason: fields.reason.value.trim(),
      },
    });
    restore();

    if (status === 401) return sessionExpired();
    if (ok) {
      requestForm.reset();
      renderRequest(data);
      Api.showAlert(
        requestAlert,
        "success",
        `Request submitted. Your reference is ${data.reference_code}. HR or an admin will review it.`
      );
    } else if (status === 400) {
      const unmatched = Api.showFieldErrors(requestForm, data);
      Api.showAlert(requestAlert, "danger", unmatched.length ? unmatched.join(" ") : "Please correct the highlighted fields.");
      if (unmatched.length) loadMyRequest(); // e.g. a pending request already exists
    } else if (status === 403) {
      Api.showAlert(requestAlert, "danger", "Admin accounts can't request password changes.");
    } else {
      Api.showAlert(requestAlert, "danger", data.detail || `Could not submit the request (HTTP ${status}).`);
    }
  });

  cancelRequestButton.addEventListener("click", async () => {
    if (!latestRequest) return;
    Api.hideAlert(requestAlert);
    const restore = Api.busy(cancelRequestButton, "Cancelling...");
    const { ok, status, data } = await Api.request(`/password-requests/${latestRequest.id}/cancel/`, {
      method: "POST",
      auth: true,
    });
    restore();
    if (status === 401) return sessionExpired();
    if (ok) {
      renderRequest(data);
      Api.showAlert(requestAlert, "info", "Your request was cancelled. You can submit a new one.");
    } else {
      Api.showAlert(requestAlert, "danger", data.detail || `Could not cancel the request (HTTP ${status}).`);
      loadMyRequest();
    }
  });

  const currentSession = Api.session.get();
  if (currentSession && currentSession.user && currentSession.user.role !== "admin") loadMyRequest();

  // ------------------------------------------------------------ my onboarding progress (applicants)

  async function loadMyOnboarding() {
    const { ok, status, data } = await Api.request("/onboarding/me/", { auth: true });
    if (status === 401) return sessionExpired();
    const stepper = document.getElementById("myOnboardingStepper");
    if (!ok) {
      stepper.textContent = "Your onboarding progress isn't available right now.";
      return;
    }
    const { el, badge, progressBar, PIPELINE_BADGES } = OnboardingUI;
    const info = data.onboarding;
    const summary = document.getElementById("myOnboardingSummary");
    const head = el("div", "d-flex flex-wrap align-items-center gap-2 mb-2");
    head.append(el("span", "fw-semibold", "Status:"), badge(PIPELINE_BADGES, info.status, info.status_label));
    if (info.current_step) head.append(el("span", "small text-muted", `Current step: ${info.current_step.name}`));
    summary.replaceChildren(head, progressBar(info.completed_steps, info.total_steps));
    OnboardingUI.renderStepper(stepper, data.steps, {
      staff: false,
      currentStepId: info.current_step ? info.current_step.id : null,
    });
  }

  if (currentSession && currentSession.user && currentSession.user.role === "applicant") {
    loadMyOnboarding();
    MyTeaching.render(document.getElementById("myTeaching"));
    DocumentsUI.mount(document.getElementById("myDocuments"), {
      basePath: "/onboarding/me/documents/",
      onExpired: sessionExpired,
    });
  }


  // Open a tab from the URL, e.g. /profile/#profile-onboarding (linked from Home
  // and the sidebar). hashchange: sidebar links clicked while already on this page.
  function openTabFromHash() {
    if (!/^#profile-[a-z-]+$/.test(window.location.hash)) return;
    const tabButton = document.querySelector(`.nav-tabs [data-bs-target="${window.location.hash}"]`);
    if (tabButton) {
      bootstrap.Tab.getOrCreateInstance(tabButton).show();
      tabButton.scrollIntoView({ block: "nearest" });
    }
  }
  // Highlight the matching Account link in the sidebar (My Profile when none matches).
  function syncSidebar() {
    const links = document.querySelectorAll("#account-nav a");
    const target = `/profile/${window.location.hash}`;
    const match = Array.from(links).some((a) => a.getAttribute("href") === target);
    links.forEach((a) => {
      const href = a.getAttribute("href");
      a.classList.toggle("active", match ? href === target : href === "/profile/");
    });
  }
  openTabFromHash();
  syncSidebar();
  window.addEventListener("hashchange", () => {
    openTabFromHash();
    syncSidebar();
  });

  load();
})();
