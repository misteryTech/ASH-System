/**
 * Shared onboarding UI: status badges, date helpers and the vertical stepper
 * used on the applicant progress page (staff) and My Profile (applicant).
 * Load after api.js.
 */
(function () {
  "use strict";

  const STEP_BADGES = {
    not_started: "bg-light text-dark border",
    scheduled: "bg-info text-dark",
    in_progress: "bg-primary",
    completed: "bg-success",
    failed: "bg-danger",
    skipped: "bg-secondary",
  };
  const PIPELINE_BADGES = {
    in_progress: "bg-primary",
    hired: "bg-success",
    not_passed: "bg-danger",
    withdrawn: "bg-secondary",
  };
  // Employment status after hiring.
  const EMPLOYMENT_BADGES = {
    active: "bg-success",
    on_leave: "bg-info text-dark",
    awol: "bg-danger",
    not_continuing: "bg-secondary",
    resigned: "bg-dark",
    terminated: "bg-danger",
  };
  const MARKER_ICONS = {
    completed: "bi-check-lg",
    failed: "bi-x-lg",
    skipped: "bi-skip-forward-fill",
    scheduled: "bi-calendar-event",
    in_progress: "bi-hourglass-split",
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function badge(map, status, label) {
    return el("span", `badge ${map[status] || "bg-secondary"}`, label);
  }

  function formatDate(value) {
    if (!value) return "";
    return new Date(value).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  }

  function formatDateTime(value) {
    if (!value) return "";
    return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  }

  /** ISO date-time -> "YYYY-MM-DD" in local time, for <input type="date">. */
  function toDateInput(value) {
    if (!value) return "";
    const d = new Date(value);
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  }

  function progressBar(done, total) {
    const percent = total ? Math.round((done / total) * 100) : 0;
    const wrap = el("div", "d-flex align-items-center gap-2");
    const bar = el("div", "progress flex-grow-1");
    bar.style.height = "8px";
    bar.style.minWidth = "80px";
    const fill = el("div", `progress-bar ${done === total && total ? "bg-success" : ""}`);
    fill.style.width = `${percent}%`;
    fill.setAttribute("role", "progressbar");
    fill.setAttribute("aria-valuenow", String(done));
    fill.setAttribute("aria-valuemin", "0");
    fill.setAttribute("aria-valuemax", String(total));
    bar.append(fill);
    wrap.append(bar, el("span", "small text-muted text-nowrap", `${done} of ${total}`));
    return wrap;
  }

  /**
   * Render the stepper into `container`.
   * steps: [{ step: {id, name, order, ...}, progress: {status, status_label, ...} }]
   * options.staff        show remarks / updated by (staff pages only)
   * options.currentStepId highlight the current step
   * options.onUpdate(row) show an "Update" button per step (omit for read-only)
   * options.history      { [stepId]: [historyRows] } adds a collapsible history list
   */
  function renderStepper(container, steps, options = {}) {
    container.replaceChildren();
    const list = el("ol", "onboarding-stepper");

    steps.forEach((row, index) => {
      const { step, progress } = row;
      const item = el("li", `step-${progress.status}`);
      if (options.currentStepId === step.id) item.classList.add("is-current");

      const marker = el("span", `step-marker is-${progress.status}`);
      const icon = MARKER_ICONS[progress.status];
      if (icon) marker.append(el("i", `bi ${icon}`));
      else marker.textContent = String(index + 1);
      marker.setAttribute("aria-hidden", "true");

      const body = el("div", "step-body");
      const head = el("div", "d-flex flex-wrap align-items-center gap-2");
      head.append(el("span", "fw-semibold", step.name), badge(STEP_BADGES, progress.status, progress.status_label));
      if (options.currentStepId === step.id) head.append(el("span", "badge bg-warning text-dark", "Current step"));
      if (options.onUpdate) {
        const button = el("button", "btn btn-outline-primary btn-sm ms-auto", "Update");
        button.type = "button";
        button.disabled = Boolean(options.locked);
        button.addEventListener("click", () => options.onUpdate(row));
        head.append(button);
      }
      body.append(head);

      const facts = [];
      if (progress.scheduled_at) facts.push(`Scheduled: ${formatDateTime(progress.scheduled_at)}`);
      if (progress.completed_at) facts.push(`Completed: ${formatDate(progress.completed_at)}`);
      if (progress.interview_type_label) facts.push(progress.interview_type_label);
      if (options.staff && progress.updated_by) facts.push(`Updated by ${progress.updated_by}`);
      if (facts.length) body.append(el("div", "small text-muted mt-1", facts.join(" · ")));
      if (options.staff && progress.remarks) body.append(el("div", "small mt-1 fst-italic", `Remarks: ${progress.remarks}`));

      const history = options.history && options.history[step.id];
      if (history && history.length) {
        const toggle = el("button", "btn btn-link btn-sm p-0 mt-1", `History (${history.length})`);
        toggle.type = "button";
        const historyList = el("ul", "list-unstyled small text-muted border-start ps-2 mt-1 mb-0 d-none");
        history.forEach((h) => historyList.append(historyItem(h)));
        toggle.addEventListener("click", () => historyList.classList.toggle("d-none"));
        body.append(toggle, historyList);
      }

      item.append(marker, body);
      list.append(item);
    });

    container.append(list);
  }

  const STATUS_LABELS = {
    not_started: "Not Started", scheduled: "Scheduled", in_progress: "In Progress",
    completed: "Completed", failed: "Failed", skipped: "Skipped",
    hired: "Hired", not_passed: "Not Passed", withdrawn: "Withdrawn", reopened: "Reopened",
  };

  function historyItem(h) {
    const li = el("li", "mb-1");
    const from = STATUS_LABELS[h.old_status] || h.old_status || "—";
    const to = STATUS_LABELS[h.new_status] || h.new_status;
    li.append(el("span", "text-dark", `${from} → ${to}`));
    const extra = [formatDateTime(h.changed_at)];
    if (h.changed_by) extra.push(`by ${h.changed_by}`);
    if (h.scheduled_at && h.new_status === "scheduled") extra.push(`for ${formatDateTime(h.scheduled_at)}`);
    li.append(` · ${extra.join(" ")}`);
    if (h.remarks) li.append(el("div", "fst-italic", h.remarks));
    return li;
  }

  // ------------------------------------------------------------ shifts (chosen upon launching)
  // An editable list (Graveyard, Dayshift, Part-time, ...) shared with ESL types / account
  // statuses: GET/POST /api/onboarding/teaching-options/?kind=shift.

  let shiftCache = null;

  async function loadShifts(force) {
    if (shiftCache && !force) return shiftCache;
    const { ok, data } = await Api.request("/onboarding/teaching-options/?kind=shift", { auth: true });
    shiftCache = ok ? data : [];
    return shiftCache;
  }

  /** Active shifts, plus the selected one if it was turned off. */
  function fillShiftSelect(select, selectedId, placeholder) {
    select.replaceChildren(new Option(placeholder || "Choose a shift...", ""));
    (shiftCache || []).forEach((s) => {
      if (!s.is_active && s.id !== selectedId) return;
      select.append(new Option(s.is_active ? s.name : `${s.name} (not in use)`, String(s.id)));
    });
    select.value = selectedId ? String(selectedId) : "";
  }

  /**
   * A "+" button after `select` (inside its .input-group) that opens a small
   * field to add a new shift, then selects it. For HR and admins.
   */
  function addShiftButton(select) {
    const group = select.closest(".input-group");
    const button = el("button", "btn btn-outline-primary");
    button.type = "button";
    button.title = "Add a new shift";
    button.setAttribute("aria-label", "Add a new shift");
    const plus = el("i", "bi bi-plus-lg");
    plus.setAttribute("aria-hidden", "true");
    button.append(plus);
    select.after(button);

    const row = el("div", "input-group input-group-sm mt-2 d-none");
    const input = el("input", "form-control");
    input.type = "text";
    input.maxLength = 60;
    input.placeholder = "New shift, e.g. Mid-shift";
    input.setAttribute("aria-label", "New shift name");
    const save = el("button", "btn btn-primary", "Add");
    save.type = "button";
    const error = el("div", "invalid-feedback");
    row.append(input, save, error);
    group.after(row);

    const close = () => {
      row.classList.add("d-none");
      input.value = "";
      input.classList.remove("is-invalid");
    };
    button.addEventListener("click", () => {
      if (!row.classList.contains("d-none")) return close();
      row.classList.remove("d-none");
      input.focus();
    });
    const submit = async () => {
      const name = input.value.trim();
      input.classList.remove("is-invalid");
      if (!name) {
        input.classList.add("is-invalid");
        error.textContent = "Enter the shift name.";
        return;
      }
      const restore = Api.busy(save, "");
      const result = await Api.request("/onboarding/teaching-options/", {
        method: "POST", auth: true, body: { kind: "shift", name },
      });
      restore();
      if (!result.ok) {
        input.classList.add("is-invalid");
        error.textContent = Object.values(result.data || {}).flat().join(" ") || `HTTP ${result.status}`;
        return;
      }
      await loadShifts(true);
      fillShiftSelect(select, result.data.id);
      select.dispatchEvent(new Event("change", { bubbles: true }));
      close();
    };
    save.addEventListener("click", submit);
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault(); // don't submit the surrounding form
        submit();
      }
    });
    return { close };
  }

  window.OnboardingUI = {
    STEP_BADGES,
    PIPELINE_BADGES,
    EMPLOYMENT_BADGES,
    STATUS_LABELS,
    el,
    badge,
    formatDate,
    formatDateTime,
    toDateInput,
    progressBar,
    renderStepper,
    historyItem,
    loadShifts,
    fillShiftSelect,
    addShiftButton,
  };
})();
