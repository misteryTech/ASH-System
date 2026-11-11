/**
 * Onboarding Pipeline (/onboarding/): step counts, filtered applicant list,
 * bulk update, CSV export and (admins) step management.
 * Reads: HR, admin, IT. Writes: HR and admin (enforced by the API).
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
  const canEdit = role === "hr" || role === "admin" || role === "it_specialist"; // step updates, bulk update

  const { el, badge, formatDate, progressBar, PIPELINE_BADGES } = OnboardingUI;
  const PAGE_SIZE = 20;

  const alertBox = document.getElementById("pipelineAlert");
  const body = document.getElementById("pipelineBody");
  const filters = document.getElementById("pipelineFilters");
  const stepSelect = document.getElementById("pipelineStep");
  const prevButton = document.getElementById("pipelinePrev");
  const nextButton = document.getElementById("pipelineNext");
  const selectAll = document.getElementById("selectAll");

  const state = { page: 1, steps: [], selected: new Map() }; // selected: id -> name

  // Filters may arrive in the URL, e.g. /onboarding/?stuck=true from the bell.
  const initial = new URLSearchParams(window.location.search);
  ["search", "step", "status", "employment", "registered_from", "registered_to"].forEach((name) => {
    if (initial.get(name) && filters.elements[name]) filters.elements[name].value = initial.get(name);
  });
  filters.elements.stuck.checked = initial.get("stuck") === "true";

  function filterQuery() {
    const query = new URLSearchParams();
    const f = filters.elements;
    if (f.search.value.trim()) query.set("search", f.search.value.trim());
    ["step", "status", "employment", "registered_from", "registered_to"].forEach((name) => {
      if (f[name].value) query.set(name, f[name].value);
    });
    if (f.stuck.checked) query.set("stuck", "true");
    return query;
  }

  // ------------------------------------------------------------ steps & counts

  async function loadSteps() {
    const { ok, data } = await Api.request("/onboarding/steps/", { auth: true });
    if (!ok) return;
    state.steps = data;

    const chosen = stepSelect.value || initial.get("step") || "";
    stepSelect.replaceChildren(new Option("Any current step", ""));
    data.forEach((step) => stepSelect.append(new Option(`${step.order}. ${step.name}`, String(step.id))));
    stepSelect.value = chosen;

    renderStepCards();
  }

  // NiceAdmin info cards, one per step. Colours and icons only follow the
  // step's position (steps are configurable, so nothing depends on names).
  const CARD_COLORS = ["sales-card", "revenue-card", "customers-card"];
  const CARD_ICONS = [
    "bi-chat-square-text", "bi-easel", "bi-headset", "bi-journal-bookmark", "bi-mortarboard",
    "bi-camera-video", "bi-file-earmark-check", "bi-people", "bi-rocket-takeoff",
  ];

  function renderStepCards() {
    const container = document.getElementById("stepCounts");
    container.replaceChildren();
    const total = state.steps.reduce((sum, step) => sum + step.current_count, 0);

    state.steps.forEach((step, index) => {
      const selected = String(step.id) === stepSelect.value;
      const col = el("div", "col-xl-4 col-md-6");
      const card = el("div", `card info-card step-card ${CARD_COLORS[index % CARD_COLORS.length]}${selected ? " is-selected" : ""}`);
      card.dataset.stepId = String(step.id);
      card.tabIndex = 0;
      card.setAttribute("role", "button");
      card.setAttribute("aria-pressed", String(selected));
      card.title = selected ? "Show all steps" : `Show applicants currently on ${step.name}`;

      const cardBody = el("div", "card-body");
      const title = el("h5", "card-title", `Step ${index + 1} `);
      title.append(el("span", "", `| ${step.name}`));

      const row = el("div", "d-flex align-items-center");
      const icon = el("div", "card-icon rounded-circle d-flex align-items-center justify-content-center flex-shrink-0");
      icon.append(el("i", `bi ${CARD_ICONS[index] || "bi-flag"}`));
      const numbers = el("div", "ps-3");
      const percent = total ? Math.round((step.current_count / total) * 100) : 0;
      numbers.append(
        el("h6", "", String(step.current_count)),
        el("span", `small pt-1 fw-bold ${step.current_count ? "text-success" : "text-muted"}`, `${percent}%`),
        el("span", "text-muted small pt-2 ps-1", "of active applicants")
      );
      row.append(icon, numbers);
      cardBody.append(title, row);
      card.append(cardBody);

      const toggle = () => {
        stepSelect.value = selected ? "" : String(step.id);
        changed();
      };
      card.addEventListener("click", toggle);
      card.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          toggle();
        }
      });
      col.append(card);
      container.append(col);
    });
  }

  // ------------------------------------------------------------ list

  function messageRow(text) {
    const row = el("tr");
    const cell = el("td", "text-center text-muted small py-4", text);
    cell.colSpan = 8;
    row.append(cell);
    return row;
  }

  function render(data) {
    body.replaceChildren();
    document.getElementById("pipelineCount").textContent = `| ${data.count} total`;
    if (!data.results.length) body.append(messageRow("No applicants match these filters."));

    data.results.forEach((applicant) => {
      const info = applicant.onboarding;
      const row = el("tr");

      const pick = el("td", canEdit ? "" : "d-none");
      const box = el("input", "form-check-input");
      box.type = "checkbox";
      box.checked = state.selected.has(applicant.id);
      box.setAttribute("aria-label", `Select ${applicant.name}`);
      box.addEventListener("change", () => {
        if (box.checked) state.selected.set(applicant.id, applicant.name);
        else state.selected.delete(applicant.id);
        updateBulkBar();
      });
      pick.append(box);

      const who = el("td");
      const link = el("a", "fw-semibold", applicant.name);
      link.href = `/applicants/${applicant.id}/progress/`;
      const avatar = el("span", "profile-avatar profile-avatar-xs rounded-circle");
      avatar.setAttribute("aria-hidden", "true");
      Layout.fillAvatar(avatar, applicant);
      const nameBlock = el("div");
      nameBlock.append(link, el("div", "small text-muted", applicant.email));
      const whoRow = el("div", "d-flex align-items-center gap-2");
      whoRow.append(avatar, nameBlock);
      who.append(whoRow);

      const stepCell = el("td", "small");
      stepCell.append(el("div", "", info.current_step ? info.current_step.name : "All steps done"));
      if (info.is_stuck) stepCell.append(el("span", "badge bg-warning text-dark", `Stuck ${info.days_on_step} days`));

      const progressCell = el("td");
      progressCell.append(progressBar(info.completed_steps, info.total_steps));

      const statusCell = el("td");
      statusCell.append(badge(PIPELINE_BADGES, info.status, info.status_label));
      if (info.status === "hired" && info.employment_status && info.employment_status !== "active") {
        statusCell.append(" ", badge(OnboardingUI.EMPLOYMENT_BADGES, info.employment_status, info.employment_status_label));
      }

      const updated = el("td", "small text-muted", info.updated_at ? Api.timeAgo(info.updated_at) : "—");
      if (info.updated_at) updated.title = OnboardingUI.formatDateTime(info.updated_at);

      row.append(pick, who, el("td", "small", applicant.contact_number || "—"),
        el("td", "small", formatDate(applicant.date_joined)), stepCell, progressCell, statusCell, updated);
      body.append(row);
    });

    const first = data.count ? (state.page - 1) * PAGE_SIZE + 1 : 0;
    const last = (state.page - 1) * PAGE_SIZE + data.results.length;
    document.getElementById("pipelineRange").textContent = data.count ? `Showing ${first}–${last} of ${data.count}` : "";
    prevButton.disabled = !data.previous;
    nextButton.disabled = !data.next;
    prevButton.parentElement.classList.toggle("disabled", !data.previous);
    nextButton.parentElement.classList.toggle("disabled", !data.next);
    selectAll.checked = data.results.length > 0 && data.results.every((a) => state.selected.has(a.id));
    state.pageRows = data.results;
  }

  let requestId = 0;

  async function load() {
    const query = filterQuery();
    query.set("page", state.page);
    query.set("page_size", PAGE_SIZE);
    const thisRequest = ++requestId;
    const { ok, status, data } = await Api.request(`/onboarding/applicants/?${query}`, { auth: true });
    if (thisRequest !== requestId) return;

    if (status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/onboarding/");
      return;
    }
    if (status === 403) {
      window.location.replace(Api.homeFor(role));
      return;
    }
    if (status === 404 && state.page > 1) {
      state.page = 1;
      load();
      return;
    }
    if (!ok) {
      body.replaceChildren(messageRow("Could not load applicants."));
      const messages = Object.values(data).flat().join(" ");
      Api.showAlert(alertBox, "danger", messages || `Could not load applicants (HTTP ${status}).`);
      return;
    }
    Api.hideAlert(alertBox);
    render(data);
  }

  function changed() {
    state.page = 1;
    renderStepCards();
    load();
  }

  let searchTimer = null;
  filters.addEventListener("submit", (event) => event.preventDefault());
  filters.elements.search.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(changed, 300);
  });
  ["step", "status", "registered_from", "registered_to", "stuck"].forEach((name) =>
    filters.elements[name].addEventListener("change", changed)
  );
  document.getElementById("clearFilters").addEventListener("click", () => {
    filters.reset();
    changed();
  });
  prevButton.addEventListener("click", () => {
    if (state.page > 1) {
      state.page -= 1;
      load();
    }
  });
  nextButton.addEventListener("click", () => {
    state.page += 1;
    load();
  });

  // ------------------------------------------------------------ export

  document.getElementById("exportButton").addEventListener("click", async (event) => {
    const restore = Api.busy(event.currentTarget, "Exporting...");
    const { ok, status } = await Api.download(`/onboarding/export.csv?${filterQuery()}`, "onboarding.csv");
    restore();
    if (!ok) Api.showAlert(alertBox, "danger", `Could not export (HTTP ${status}).`);
  });

  // ------------------------------------------------------------ bulk update (HR / admin)

  const bulkBar = document.getElementById("bulkBar");
  const bulkModalEl = document.getElementById("bulkModal");
  const bulkForm = document.getElementById("bulkForm");
  const bulkAlert = document.getElementById("bulkAlert");
  const bulkResults = document.getElementById("bulkResults");
  const bulkFields = document.getElementById("bulkFields");
  const bulkSubmit = document.getElementById("bulkSubmit");

  function updateBulkBar() {
    document.getElementById("bulkCount").textContent = String(state.selected.size);
    bulkBar.classList.toggle("d-none", !canEdit || state.selected.size === 0);
  }

  selectAll.addEventListener("change", () => {
    (state.pageRows || []).forEach((a) => {
      if (selectAll.checked) state.selected.set(a.id, a.name);
      else state.selected.delete(a.id);
    });
    body.querySelectorAll('input[type="checkbox"]').forEach((box) => (box.checked = selectAll.checked));
    updateBulkBar();
  });
  document.getElementById("bulkClear").addEventListener("click", () => {
    state.selected.clear();
    selectAll.checked = false;
    body.querySelectorAll('input[type="checkbox"]').forEach((box) => (box.checked = false));
    updateBulkBar();
  });

  // Shift for the last step (launching); HR/admins can add a new one from the "+".
  // Adding a new shift to the list is for HR and admins; IT can still choose one.
  const bulkShiftAdder = role === "it_specialist" ? null : OnboardingUI.addShiftButton(bulkForm.elements.shift);

  function syncBulkFields() {
    const step = state.steps.find((s) => String(s.id) === bulkForm.elements.step_id.value);
    const completing = bulkForm.elements.status.value === "completed";
    document.getElementById("bulkInterviewGroup").classList.toggle("d-none", !(completing && step && step.requires_interview_type));
    const launching = completing && step && state.steps.length && step.id === state.steps[state.steps.length - 1].id;
    const shiftGroup = document.getElementById("bulkShiftGroup");
    if (launching && shiftGroup.classList.contains("d-none")) {
      OnboardingUI.loadShifts().then(() => OnboardingUI.fillShiftSelect(bulkForm.elements.shift, null, "Keep each one's shift / choose..."));
    }
    if (!launching && bulkShiftAdder) bulkShiftAdder.close();
    shiftGroup.classList.toggle("d-none", !launching);
    document.getElementById("bulkDateLabel").textContent = completing ? "Completed on" : "Scheduled for";
    bulkForm.elements.date.max = completing ? OnboardingUI.toDateInput(new Date()) : "";
  }

  document.getElementById("bulkButton").addEventListener("click", () => {
    Api.hideAlert(bulkAlert);
    Api.clearFieldErrors(bulkForm);
    bulkForm.reset();
    bulkResults.classList.add("d-none");
    bulkFields.classList.remove("d-none");
    bulkSubmit.classList.remove("d-none");
    document.getElementById("bulkCancel").textContent = "Cancel";
    const select = bulkForm.elements.step_id;
    select.replaceChildren();
    state.steps.forEach((step) => select.append(new Option(`${step.order}. ${step.name}`, String(step.id))));
    if (stepSelect.value) select.value = stepSelect.value;
    bulkForm.elements.date.value = OnboardingUI.toDateInput(new Date());
    document.getElementById("bulkSummary").textContent =
      `${state.selected.size} applicant${state.selected.size === 1 ? "" : "s"} selected. The step order rules apply to each ` +
      "applicant; anyone who can't be updated is listed with the reason.";
    syncBulkFields();
    bootstrap.Modal.getOrCreateInstance(bulkModalEl).show();
  });
  bulkForm.elements.step_id.addEventListener("change", syncBulkFields);
  bulkForm.elements.status.addEventListener("change", syncBulkFields);
  Api.clearErrorsOnEdit(bulkForm);

  function resultList(title, entries, describe, cls) {
    if (!entries.length) return null;
    const wrap = el("div", "mb-2");
    wrap.append(el("div", `fw-semibold ${cls}`, `${title} (${entries.length})`));
    const list = el("ul", "mb-0 ps-3");
    entries.forEach((entry) => list.append(el("li", "", describe(entry))));
    wrap.append(list);
    return wrap;
  }

  bulkForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (bulkResults.classList.contains("d-none") === false) return;
    Api.hideAlert(bulkAlert);
    Api.clearFieldErrors(bulkForm);
    const f = bulkForm.elements;
    if (!f.date.value) {
      Api.showFieldErrors(bulkForm, { date: ["Choose a date."] });
      return;
    }
    const payload = {
      applicant_ids: [...state.selected.keys()],
      step_id: Number(f.step_id.value),
      status: f.status.value,
      date: f.date.value,
      remarks: f.remarks.value.trim(),
    };
    if (!document.getElementById("bulkInterviewGroup").classList.contains("d-none") && f.interview_type.value) {
      payload.interview_type = f.interview_type.value;
    }
    if (!document.getElementById("bulkShiftGroup").classList.contains("d-none") && f.shift.value) {
      payload.shift = Number(f.shift.value);
    }

    const restore = Api.busy(bulkSubmit, "Applying...");
    const { ok, status, data } = await Api.request("/onboarding/bulk-update/", { method: "POST", auth: true, body: payload });
    restore();
    if (!ok) {
      const unmatched = status === 400 ? Api.showFieldErrors(bulkForm, data) : [data.detail || `HTTP ${status}`];
      if (unmatched.length) Api.showAlert(bulkAlert, "danger", unmatched.join(" "));
      return;
    }

    bulkFields.classList.add("d-none");
    bulkSubmit.classList.add("d-none");
    document.getElementById("bulkCancel").textContent = "Close";
    bulkResults.replaceChildren(
      ...[
        resultList("Updated", data.updated, (e) => e.name, "text-success"),
        resultList("Already up to date", data.unchanged, (e) => e.name, "text-muted"),
        resultList("Skipped", data.skipped, (e) => `${e.name || `#${e.id}`}: ${e.reason}`, "text-danger"),
      ].filter(Boolean)
    );
    bulkResults.classList.remove("d-none");
    document.getElementById("bulkSummary").textContent =
      `${data.updated.length} updated, ${data.unchanged.length} unchanged, ${data.skipped.length} skipped.`;

    data.updated.concat(data.unchanged).forEach((e) => state.selected.delete(e.id));
    updateBulkBar();
    loadSteps();
    load();
  });

  // ------------------------------------------------------------ manage steps (admin)

  const stepsModalEl = document.getElementById("stepsModal");
  const stepsBody = document.getElementById("stepsBody");
  const stepsAlert = document.getElementById("stepsAlert");

  async function loadAllSteps() {
    const { ok, data } = await Api.request("/onboarding/steps/?include_inactive=true", { auth: true });
    if (!ok) return;
    stepsBody.replaceChildren();
    data.forEach((step) => {
      const row = el("tr");
      const order = el("input", "form-control form-control-sm");
      order.type = "number";
      order.min = "0";
      order.value = step.order;
      order.setAttribute("aria-label", `Order of ${step.name}`);
      const name = el("input", "form-control form-control-sm");
      name.maxLength = 100;
      name.value = step.name;
      name.setAttribute("aria-label", "Step name");
      const active = el("input", "form-check-input");
      active.type = "checkbox";
      active.checked = step.is_active;
      active.setAttribute("aria-label", `${step.name} active`);
      const interview = el("input", "form-check-input");
      interview.type = "checkbox";
      interview.checked = step.requires_interview_type;
      interview.setAttribute("aria-label", `${step.name} requires interview type`);
      const save = el("button", "btn btn-outline-primary btn-sm", "Save");
      save.type = "button";
      save.addEventListener("click", async () => {
        Api.hideAlert(stepsAlert);
        const restore = Api.busy(save, "");
        const result = await Api.request(`/onboarding/steps/${step.id}/`, {
          method: "PATCH",
          auth: true,
          body: { order: Number(order.value), name: name.value.trim(), is_active: active.checked, requires_interview_type: interview.checked },
        });
        restore();
        if (result.ok) {
          Api.showAlert(stepsAlert, "success", `Saved "${result.data.name}". Everyone's progress was recalculated.`);
          loadAllSteps();
          loadSteps();
          load();
        } else {
          Api.showAlert(stepsAlert, "danger", Object.values(result.data).flat().join(" ") || `HTTP ${result.status}`);
        }
      });

      const cell = (child, cls) => {
        const td = el("td", cls);
        td.append(child);
        return td;
      };
      row.append(cell(order), cell(name), cell(active, "text-center"), cell(interview, "text-center"), cell(save, "text-end"));
      if (!step.is_active) row.classList.add("table-secondary");
      stepsBody.append(row);
    });
    const maxOrder = data.reduce((max, s) => Math.max(max, s.order), 0);
    document.getElementById("newStepOrder").value = maxOrder + 1;
  }

  document.getElementById("manageStepsButton").addEventListener("click", () => {
    Api.hideAlert(stepsAlert);
    loadAllSteps();
    bootstrap.Modal.getOrCreateInstance(stepsModalEl).show();
  });

  document.getElementById("addStepButton").addEventListener("click", async (event) => {
    Api.hideAlert(stepsAlert);
    const name = document.getElementById("newStepName").value.trim();
    if (!name) {
      Api.showAlert(stepsAlert, "warning", "Enter a name for the new step.");
      return;
    }
    const restore = Api.busy(event.currentTarget, "");
    const { ok, status, data } = await Api.request("/onboarding/steps/", {
      method: "POST",
      auth: true,
      body: {
        name,
        order: Number(document.getElementById("newStepOrder").value || 0),
        requires_interview_type: document.getElementById("newStepInterview").checked,
      },
    });
    restore();
    if (ok) {
      document.getElementById("newStepName").value = "";
      document.getElementById("newStepInterview").checked = false;
      Api.showAlert(stepsAlert, "success", `Added "${data.name}". Every applicant now has it as "Not Started".`);
      loadAllSteps();
      loadSteps();
      load();
    } else {
      Api.showAlert(stepsAlert, "danger", Object.values(data).flat().join(" ") || `HTTP ${status}`);
    }
  });

  // ------------------------------------------------------------ start

  loadSteps().then(load);
})();
