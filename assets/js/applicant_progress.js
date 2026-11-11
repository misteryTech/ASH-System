/**
 * Applicant Progress (/applicants/<id>/progress/): details, required
 * documents (documents_ui.js), employment status after hiring (AWOL,
 * resigned, ...), stepper with per-step updates and history, withdraw / reopen.
 * HR and admins edit; IT reads only. The API enforces every rule.
 */
(function () {
  "use strict";

  const STAFF_ROLES = ["hr", "admin", "it_specialist"];
  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  const role = current.user && current.user.role;
  if (!STAFF_ROLES.includes(role)) {
    window.location.replace(Api.homeFor(role));
    return;
  }
  const canEdit = role === "hr" || role === "admin"; // withdraw, employment status, adding shifts
  const canEditSteps = canEdit || role === "it_specialist"; // step updates (and documents, via the API)
  const isAdmin = role === "admin";

  const { el, badge, formatDate, formatDateTime, toDateInput, progressBar, PIPELINE_BADGES } = OnboardingUI;
  const applicantId = document.getElementById("progressPage").dataset.applicantId;
  const pagePath = `/applicants/${applicantId}/progress/`;
  const alertBox = document.getElementById("progressAlert");
  let data = null;
  let documents = null;
  let allocation = null;

  function sessionExpired() {
    Api.session.clear();
    Api.goToLogin("expired", pagePath);
  }

  function addDetail(list, label, value) {
    list.append(el("dt", "col-5 text-muted fw-normal", label), el("dd", "col-7 mb-1", value || "—"));
  }

  function yesNo(answer) {
    return answer === true ? "Yes" : answer === false ? "No" : "Not answered";
  }

  // ------------------------------------------------------------ render

  function render(history) {
    const { applicant, onboarding, steps } = data;
    document.getElementById("breadcrumbName").textContent = applicant.name;
    document.getElementById("applicantName").textContent = applicant.name;
    Layout.fillAvatar(document.getElementById("applicantAvatar"), applicant);

    const badges = document.getElementById("pipelineBadges");
    badges.replaceChildren(badge(PIPELINE_BADGES, onboarding.status, onboarding.status_label));
    if (onboarding.is_stuck) badges.append(el("span", "badge bg-warning text-dark", `Stuck ${onboarding.days_on_step} days`));
    if (onboarding.reopened) badges.append(el("span", "badge bg-light text-dark border", "Reopened by admin"));
    if (!applicant.is_active) badges.append(el("span", "badge bg-secondary", "Account inactive"));
    document.getElementById("pipelineProgress").replaceChildren(progressBar(onboarding.completed_steps, onboarding.total_steps));

    const withdrawn = document.getElementById("withdrawnInfo");
    withdrawn.classList.toggle("d-none", onboarding.status !== "withdrawn");
    if (onboarding.status === "withdrawn") {
      withdrawn.textContent = `Withdrawn ${formatDateTime(onboarding.withdrawn_at)}` +
        (onboarding.withdrawn_by ? ` by ${onboarding.withdrawn_by}` : "") + `. Reason: ${onboarding.withdrawn_reason}`;
    }
    const hired = document.getElementById("hiredInfo");
    hired.classList.toggle("d-none", onboarding.status !== "hired");
    if (onboarding.status === "hired") hired.textContent = `Hired on ${formatDate(onboarding.hired_at)}.`;

    const details = document.getElementById("applicantDetails");
    details.replaceChildren();
    addDetail(details, "Email", applicant.email);
    addDetail(details, "Contact", applicant.contact_number);
    addDetail(details, "Registered", formatDate(applicant.date_joined));
    addDetail(details, "Birthdate", applicant.birthdate ? formatDate(`${applicant.birthdate}T00:00:00`) : "");
    addDetail(details, "Sex", applicant.sex ? applicant.sex[0].toUpperCase() + applicant.sex.slice(1) : "");
    addDetail(details, "Address", applicant.address);
    addDetail(details, "Current step", onboarding.current_step ? onboarding.current_step.name : "All steps done");
    addDetail(details, "Shift", onboarding.shift ? onboarding.shift.name : "Not chosen yet (chosen upon launching)");

    const screening = document.getElementById("screeningDetails");
    screening.replaceChildren();
    addDetail(screening, "BPO experience", yesNo(applicant.has_bpo_experience));
    addDetail(screening, "ESL experience", yesNo(applicant.has_esl_experience));
    addDetail(screening, "Can start very soon", yesNo(applicant.can_start_soon));

    // Withdraw: HR/admin while not withdrawn and not locked. Reopen: admin while locked.
    document.getElementById("withdrawButton").classList.toggle("d-none", !(canEdit && !onboarding.is_locked));
    document.getElementById("reopenButton").classList.toggle("d-none", !(isAdmin && onboarding.is_locked));

    const lockedNote = document.getElementById("lockedNote");
    lockedNote.classList.toggle("d-none", !(canEditSteps && onboarding.is_locked));
    lockedNote.textContent = onboarding.is_locked
      ? `This applicant is ${onboarding.status_label.toLowerCase()}, so steps are locked.` +
        (isAdmin ? " Reopen them to make changes." : " An admin must reopen them before steps can be changed.")
      : "";

    const byStep = {};
    const pipelineEvents = [];
    history.forEach((row) => {
      if (row.step) (byStep[row.step.id] = byStep[row.step.id] || []).push(row);
      else pipelineEvents.push(row);
    });
    OnboardingUI.renderStepper(document.getElementById("stepper"), steps, {
      staff: true,
      currentStepId: onboarding.current_step ? onboarding.current_step.id : null,
      onUpdate: canEditSteps ? openStepModal : null,
      locked: onboarding.is_locked,
      history: byStep,
    });

    renderEmployment(onboarding);

    const eventsCard = document.getElementById("pipelineEventsCard");
    eventsCard.classList.toggle("d-none", !pipelineEvents.length);
    const eventsList = document.getElementById("pipelineEvents");
    eventsList.replaceChildren(...pipelineEvents.map(OnboardingUI.historyItem));
  }

  // ------------------------------------------------------------ employment status (hired only)

  let employmentHistory = [];

  function renderEmployment(onboarding) {
    const hired = onboarding.status === "hired";
    document.getElementById("employmentCard").classList.toggle("d-none", !hired);
    if (!hired) return;
    document.getElementById("employmentButton").classList.toggle("d-none", !canEdit);

    const current = document.getElementById("employmentCurrent");
    const line = el("div", "d-flex flex-wrap align-items-center gap-2");
    line.append(badge(OnboardingUI.EMPLOYMENT_BADGES, onboarding.employment_status, onboarding.employment_status_label || "Active"));
    if (onboarding.employment_since) {
      line.append(el("span", "small text-muted", `since ${formatDate(`${onboarding.employment_since}T00:00:00`)}`));
    }
    current.replaceChildren(line);
    if (onboarding.employment_remarks) current.append(el("p", "small mb-0 mt-2", onboarding.employment_remarks));
    if (onboarding.employment_updated_by) {
      current.append(el("div", "small text-muted mt-1", `Updated by ${onboarding.employment_updated_by}`));
    }

    document.getElementById("employmentHistoryTitle").classList.toggle("d-none", !employmentHistory.length);
    document.getElementById("employmentHistory").replaceChildren(...employmentHistory.map((row) => {
      const item = el("li", "border-start border-2 ps-2 mb-2");
      const head = el("div");
      head.append(
        row.old_status_label ? `${row.old_status_label} → ` : "",
        el("strong", "", row.new_status_label),
        el("span", "text-muted", ` · effective ${formatDate(`${row.effective_date}T00:00:00`)}`)
      );
      item.append(head);
      if (row.remarks) item.append(el("div", "", row.remarks));
      item.append(el("div", "text-muted", `${row.changed_by || "Someone"} · ${formatDateTime(row.changed_at)}`));
      return item;
    }));
  }

  const employmentModalEl = document.getElementById("employmentModal");
  const employmentForm = document.getElementById("employmentForm");
  const employmentAlert = document.getElementById("employmentAlert");

  function syncEmploymentFields() {
    const active = employmentForm.elements.status.value === "active";
    document.getElementById("employmentRemarksHint").textContent = active ? "(optional)" : "(required)";
  }

  document.getElementById("employmentButton").addEventListener("click", () => {
    Api.hideAlert(employmentAlert);
    Api.clearFieldErrors(employmentForm);
    employmentForm.reset();
    const f = employmentForm.elements;
    f.status.value = data.onboarding.employment_status || "active";
    f.effective_date.max = toDateInput(new Date());
    if (data.onboarding.hired_at) f.effective_date.min = toDateInput(data.onboarding.hired_at);
    document.getElementById("employmentTitle").textContent = `Employment status: ${data.applicant.name}`;
    syncEmploymentFields();
    bootstrap.Modal.getOrCreateInstance(employmentModalEl).show();
  });
  employmentForm.elements.status.addEventListener("change", syncEmploymentFields);
  Api.clearErrorsOnEdit(employmentForm);

  employmentForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(employmentAlert);
    Api.clearFieldErrors(employmentForm);
    const f = employmentForm.elements;
    const body = { status: f.status.value, remarks: f.remarks.value.trim() };
    if (f.effective_date.value) body.effective_date = f.effective_date.value;
    if (body.status !== "active" && !body.remarks) {
      Api.showFieldErrors(employmentForm, { remarks: ["A remark is required (for example the reason or what happened)."] });
      return;
    }
    const restore = Api.busy(document.getElementById("employmentSubmit"), "Saving...");
    const { ok, status, data: result } = await Api.request(`/onboarding/applicants/${applicantId}/employment/`, {
      method: "POST",
      auth: true,
      body,
    });
    restore();
    if (status === 401) return sessionExpired();
    if (ok) {
      bootstrap.Modal.getOrCreateInstance(employmentModalEl).hide();
      Api.showAlert(alertBox, "success", `${data.applicant.name} is now ${result.onboarding.employment_status_label}.`);
      load();
      return;
    }
    const unmatched = status === 400 ? Api.showFieldErrors(employmentForm, result) : [result.detail || `HTTP ${status}`];
    if (unmatched.length) Api.showAlert(employmentAlert, "danger", unmatched.join(" "));
  });

  async function load() {
    const [detail, history, employment] = await Promise.all([
      Api.request(`/onboarding/applicants/${applicantId}/`, { auth: true }),
      Api.request(`/onboarding/applicants/${applicantId}/history/?page_size=100`, { auth: true }),
      Api.request(`/onboarding/applicants/${applicantId}/employment/`, { auth: true }),
    ]);
    employmentHistory = employment.ok ? employment.data : [];
    if (detail.status === 401) return sessionExpired();
    document.getElementById("progressLoading").classList.add("d-none");
    if (!detail.ok) {
      const message = detail.status === 404 ? "This applicant doesn't exist." : detail.data.detail || `HTTP ${detail.status}`;
      Api.showAlert(alertBox, "danger", `Could not load progress. ${message}`);
      return;
    }
    data = detail.data;
    render(history.ok ? history.data.results : []);
    document.getElementById("progressContent").classList.remove("d-none");
    // Required documents: mounted once, reloaded after each change (hire / reopen locks or unlocks them).
    const steps = data.steps;
    if (!documents) {
      documents = DocumentsUI.mount(document.getElementById("documentsChecklist"), {
        basePath: `/onboarding/applicants/${applicantId}/documents/`,
        onExpired: sessionExpired,
        hiringStepName: steps.length ? steps[steps.length - 1].step.name : undefined,
      });
    } else {
      documents.reload();
    }
    // Table & Equipment (reloaded too: withdrawing or hiring changes what's allowed).
    if (!allocation) {
      allocation = TableAllocation.mount(document.getElementById("progressAllocation"), {
        teacherId: Number(applicantId),
        teacherName: data.applicant.name,
        onExpired: sessionExpired,
      });
    } else {
      allocation.reload();
    }
  }

  // ------------------------------------------------------------ update a step

  const stepModalEl = document.getElementById("stepModal");
  const stepForm = document.getElementById("stepForm");
  const stepAlert = document.getElementById("stepAlert");
  let editing = null;

  if (!isAdmin) stepForm.querySelector("[data-admin-option]").remove();

  // Shift (last step only): list loaded once; HR/admins can add a new one from the "+".
  const shiftSelect = stepForm.elements.shift;
  const shiftAdder = canEdit ? OnboardingUI.addShiftButton(shiftSelect) : null;
  OnboardingUI.loadShifts();

  function isLastStep(step) {
    const steps = data.steps;
    return steps.length > 0 && steps[steps.length - 1].step.id === step.id;
  }

  function syncStepFields() {
    const status = stepForm.elements.status.value;
    document.getElementById("completedGroup").classList.toggle("d-none", status !== "completed");
    document.getElementById("interviewGroup").classList.toggle("d-none", !editing.step.requires_interview_type);
    document.getElementById("shiftGroup").classList.toggle("d-none", !isLastStep(editing.step));
    const needsRemark = status === "failed" || status === "skipped";
    document.getElementById("remarksHint").textContent = needsRemark ? "(required)" : "(optional)";
  }

  async function openStepModal(row) {
    editing = row;
    Api.hideAlert(stepAlert);
    Api.clearFieldErrors(stepForm);
    const f = stepForm.elements;
    document.getElementById("stepModalTitle").textContent = `Update: ${row.step.name}`;
    f.status.value = row.progress.status;
    if (f.status.value !== row.progress.status) f.status.value = "not_started"; // e.g. "skipped" for non-admins
    f.scheduled_at.value = toDateInput(row.progress.scheduled_at);
    f.completed_at.value = toDateInput(row.progress.completed_at);
    f.completed_at.max = toDateInput(new Date());
    f.interview_type.value = row.progress.interview_type || "";
    if (shiftAdder) shiftAdder.close();
    if (isLastStep(row.step)) {
      await OnboardingUI.loadShifts();
      OnboardingUI.fillShiftSelect(f.shift, data.onboarding.shift ? data.onboarding.shift.id : null);
    }
    f.remarks.value = "";
    syncStepFields();
    bootstrap.Modal.getOrCreateInstance(stepModalEl).show();
  }

  stepForm.elements.status.addEventListener("change", syncStepFields);
  Api.clearErrorsOnEdit(stepForm);

  stepForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!editing) return;
    Api.hideAlert(stepAlert);
    Api.clearFieldErrors(stepForm);
    const f = stepForm.elements;
    const status = f.status.value;
    const errors = {};
    if ((status === "failed" || status === "skipped") && !f.remarks.value.trim()) {
      errors.remarks = [`A remark is required when ${status === "failed" ? "marking a step as failed" : "skipping a step"}.`];
    }
    if (status === "scheduled" && !f.scheduled_at.value) errors.scheduled_at = ["Choose the scheduled date."];
    if (status === "completed" && editing.step.requires_interview_type && !f.interview_type.value) {
      errors.interview_type = ["Choose the interview type (AI or Human) before completing this step."];
    }
    if (status === "completed" && isLastStep(editing.step) && !f.shift.value) {
      errors.shift = ["Choose the shift (for example Graveyard, Dayshift or Part-time) before launching."];
    }
    if (Object.keys(errors).length) {
      Api.showFieldErrors(stepForm, errors);
      return;
    }

    const body = { status, scheduled_at: f.scheduled_at.value || null, remarks: f.remarks.value.trim() };
    if (status === "completed" && f.completed_at.value) body.completed_at = f.completed_at.value;
    if (editing.step.requires_interview_type) body.interview_type = f.interview_type.value || null;
    if (isLastStep(editing.step) && f.shift.value) body.shift = Number(f.shift.value);

    const restore = Api.busy(document.getElementById("stepSubmit"), "Saving...");
    const { ok, status: code, data: result } = await Api.request(
      `/onboarding/applicants/${applicantId}/steps/${editing.step.id}/`,
      { method: "PATCH", auth: true, body }
    );
    restore();
    if (code === 401) return sessionExpired();
    if (ok) {
      bootstrap.Modal.getOrCreateInstance(stepModalEl).hide();
      Api.showAlert(alertBox, "success", `Updated ${editing.step.name}: ${result.progress.status_label}.`);
      load();
      if (window.Notifications) window.Notifications.refresh();
      return;
    }
    const unmatched = code === 400 ? Api.showFieldErrors(stepForm, result) : [result.detail || `HTTP ${code}`];
    if (unmatched.length) Api.showAlert(stepAlert, "danger", unmatched.join(" "));
  });

  // ------------------------------------------------------------ withdraw / reopen

  const reasonModalEl = document.getElementById("reasonModal");
  const reasonForm = document.getElementById("reasonForm");
  const reasonAlert = document.getElementById("reasonAlert");
  let reasonAction = null;

  function openReason(action) {
    reasonAction = action;
    Api.hideAlert(reasonAlert);
    Api.clearFieldErrors(reasonForm);
    reasonForm.reset();
    const withdrawing = action === "withdraw";
    document.getElementById("reasonTitle").textContent = withdrawing ? "Withdraw applicant" : "Reopen applicant";
    document.getElementById("reasonText").textContent = withdrawing
      ? `${data.applicant.name} will be marked as withdrawn and their steps locked until an admin reopens them.`
      : `${data.applicant.name}'s steps will be unlocked so they can be edited again.`;
    const submit = document.getElementById("reasonSubmit");
    submit.className = `btn ${withdrawing ? "btn-danger" : "btn-primary"}`;
    submit.textContent = withdrawing ? "Withdraw" : "Reopen";
    bootstrap.Modal.getOrCreateInstance(reasonModalEl).show();
  }

  document.getElementById("withdrawButton").addEventListener("click", () => openReason("withdraw"));
  document.getElementById("reopenButton").addEventListener("click", () => openReason("reopen"));
  Api.clearErrorsOnEdit(reasonForm);

  reasonForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(reasonAlert);
    Api.clearFieldErrors(reasonForm);
    const reason = reasonForm.elements.reason.value.trim();
    if (!reason) {
      Api.showFieldErrors(reasonForm, { reason: ["A reason is required."] });
      return;
    }
    const restore = Api.busy(document.getElementById("reasonSubmit"), "Saving...");
    const { ok, status, data: result } = await Api.request(`/onboarding/applicants/${applicantId}/${reasonAction}/`, {
      method: "POST",
      auth: true,
      body: { reason },
    });
    restore();
    if (status === 401) return sessionExpired();
    if (ok) {
      bootstrap.Modal.getOrCreateInstance(reasonModalEl).hide();
      Api.showAlert(alertBox, "success", reasonAction === "withdraw" ? "Applicant withdrawn." : "Applicant reopened.");
      load();
      return;
    }
    const unmatched = status === 400 ? Api.showFieldErrors(reasonForm, result) : [result.detail || `HTTP ${status}`];
    if (unmatched.length) Api.showAlert(reasonAlert, "danger", unmatched.join(" "));
  });

  load();
})();
