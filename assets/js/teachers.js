/**
 * Hired Teachers (/teachers/): counts per employment status (click a card to
 * filter) and a searchable, paged list of hired applicants. Clicking a teacher
 * opens a profile panel: teaching profile (platform accounts, teaching_accounts.js),
 * hiring status with history, the documents they submitted (documents_ui.js)
 * and their details. Staff only; the status itself
 * is changed on each applicant's progress page.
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
  const canEdit = role === "hr" || role === "admin"; // IT views only

  const { el, badge, formatDate, EMPLOYMENT_BADGES } = OnboardingUI;
  const CARD_ICONS = {
    active: "bi-person-check",
    on_leave: "bi-calendar2-minus",
    awol: "bi-exclamation-triangle",
    not_continuing: "bi-pause-circle",
    resigned: "bi-box-arrow-right",
    terminated: "bi-person-x",
  };
  // NiceAdmin card colours: revenue = green, sales = blue, customers = orange.
  const CARD_COLORS = {
    active: "revenue-card",
    on_leave: "sales-card",
    awol: "customers-card",
    not_continuing: "sales-card",
    resigned: "sales-card",
    terminated: "customers-card",
  };

  const filters = document.getElementById("teacherFilters");
  const body = document.getElementById("teachersTableBody");
  const alertBox = document.getElementById("teachersAlert");
  const prev = document.getElementById("teachersPrev");
  const next = document.getElementById("teachersNext");
  const PAGE_SIZE = 10;
  const state = { page: 1 };

  // ?employment=awol in the URL preselects the filter.
  const initial = new URLSearchParams(window.location.search);
  if (initial.get("employment")) filters.elements.employment.value = initial.get("employment");

  function sessionExpired() {
    Api.session.clear();
    Api.goToLogin("expired", "/teachers/");
  }

  function query() {
    const q = new URLSearchParams({ status: "hired" });
    const f = filters.elements;
    if (f.search.value.trim()) q.set("search", f.search.value.trim());
    if (f.employment.value) q.set("employment", f.employment.value);
    if (f.esl_type.value) q.set("esl_type", f.esl_type.value);
    if (f.shift.value) q.set("shift", f.shift.value);
    q.set("ordering", f.ordering.value);
    return q;
  }

  // ------------------------------------------------------------ status cards

  async function loadSummary() {
    const { ok, status, data } = await Api.request("/onboarding/teachers/summary/", { auth: true });
    if (status === 401) return sessionExpired();
    if (!ok) return;
    const container = document.getElementById("teacherStatusCards");
    const selected = filters.elements.employment.value;
    container.replaceChildren(...data.statuses.map((item) => {
      const col = el("div", "col-xxl-2 col-lg-4 col-md-4 col-6");
      const card = el("div", `card info-card ${CARD_COLORS[item.status] || "sales-card"} mb-0 h-100 status-filter-card`);
      card.tabIndex = 0;
      card.setAttribute("role", "button");
      card.setAttribute("aria-pressed", String(selected === item.status));
      card.title = `Show ${item.label} teachers`;
      if (selected === item.status) card.classList.add("border", "border-primary");

      const cardBody = el("div", "card-body pb-3");
      cardBody.append(el("h5", "card-title pb-2", item.label));
      const row = el("div", "d-flex align-items-center");
      const icon = el("div", "card-icon rounded-circle d-flex align-items-center justify-content-center");
      const i = el("i", `bi ${CARD_ICONS[item.status] || "bi-person"}`);
      i.setAttribute("aria-hidden", "true");
      icon.append(i);
      const numbers = el("div", "ps-3");
      numbers.append(el("h6", "", String(item.count)));
      const share = data.total ? Math.round((item.count / data.total) * 100) : 0;
      numbers.append(el("span", "small text-muted", `${share}% of hired`));
      row.append(icon, numbers);
      cardBody.append(row);
      card.append(cardBody);

      const toggle = () => {
        filters.elements.employment.value = selected === item.status ? "" : item.status;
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
      return col;
    }));
  }

  /** Hire date, with the shift chosen upon launching. */
  function hiredCell(info) {
    const cell = el("td", "small");
    cell.append(el("div", "", info.hired_at ? formatDate(info.hired_at) : "—"));
    cell.append(info.shift
      ? el("span", "badge bg-light text-dark border", info.shift.name)
      : el("span", "text-muted", "No shift"));
    return cell;
  }

  // ------------------------------------------------------------ teacher profile panel

  const panelEl = document.getElementById("teacherPanel");
  const panelAlert = document.getElementById("teacherPanelAlert");
  let panelToken = 0;

  function addDetail(list, label, value) {
    list.append(el("dt", "col-5 text-muted fw-normal", label), el("dd", "col-7 mb-1", value || "—"));
  }

  function yesNo(answer) {
    return answer === true ? "Yes" : answer === false ? "No" : "Not answered";
  }

  function day(value) {
    return value ? formatDate(`${value}T00:00:00`) : "";
  }

  /** The shift, with a Change control for HR and admins (POST /onboarding/applicants/<id>/shift/). */
  function shiftCell(id, onboarding) {
    const cell = el("dd", "col-7 mb-1");
    const show = (refocus) => {
      cell.replaceChildren(el("span", "", onboarding.shift ? onboarding.shift.name : "Not chosen"));
      if (canEdit && onboarding.status === "hired") {
        const change = el("button", "btn btn-link btn-sm p-0 ms-2", "Change");
        change.type = "button";
        change.addEventListener("click", edit);
        cell.append(change);
        // Keep focus inside the panel after the editor closes (otherwise Esc stops closing it).
        if (refocus) change.focus();
      }
    };
    const edit = async () => {
      await OnboardingUI.loadShifts();
      const group = el("div", "input-group input-group-sm has-validation");
      const select = el("select", "form-select");
      select.setAttribute("aria-label", "Shift");
      OnboardingUI.fillShiftSelect(select, onboarding.shift ? onboarding.shift.id : null);
      const save = el("button", "btn btn-primary", "Save");
      save.type = "button";
      const cancel = el("button", "btn btn-outline-secondary", "Cancel");
      cancel.type = "button";
      const error = el("div", "invalid-feedback");
      group.append(select, save, cancel, error);
      cell.replaceChildren(group);
      OnboardingUI.addShiftButton(select);
      select.focus();
      cancel.addEventListener("click", () => show(true));
      save.addEventListener("click", async () => {
        select.classList.remove("is-invalid");
        if (!select.value) {
          select.classList.add("is-invalid");
          error.textContent = "Choose the shift.";
          return;
        }
        const restore = Api.busy(save, "");
        const result = await Api.request(`/onboarding/applicants/${id}/shift/`, {
          method: "POST", auth: true, body: { shift: Number(select.value) },
        });
        restore();
        if (result.status === 401) return sessionExpired();
        if (!result.ok) {
          select.classList.add("is-invalid");
          error.textContent = Object.values(result.data || {}).flat().join(" ") || `HTTP ${result.status}`;
          return;
        }
        onboarding.shift = result.data.onboarding.shift;
        show(true);
        load(); // the list shows the shift too
      });
    };
    show();
    return cell;
  }

  async function openTeacher(id) {
    const token = ++panelToken;
    Api.hideAlert(panelAlert);
    document.getElementById("teacherPanelLoading").classList.remove("d-none");
    document.getElementById("teacherPanelContent").classList.add("d-none");
    document.getElementById("teacherPanelTitle").textContent = "Loading...";
    document.getElementById("teacherPanelEmail").textContent = "";
    document.getElementById("teacherPanelAvatar").replaceChildren();
    bootstrap.Offcanvas.getOrCreateInstance(panelEl).show();

    const [detail, employment] = await Promise.all([
      Api.request(`/onboarding/applicants/${id}/`, { auth: true }),
      Api.request(`/onboarding/applicants/${id}/employment/`, { auth: true }),
    ]);
    if (token !== panelToken) return; // another teacher was opened meanwhile
    if (detail.status === 401) return sessionExpired();
    document.getElementById("teacherPanelLoading").classList.add("d-none");
    if (!detail.ok) {
      document.getElementById("teacherPanelTitle").textContent = "Teacher";
      Api.showAlert(panelAlert, "danger", `Could not load this teacher. ${detail.data.detail || `HTTP ${detail.status}`}`);
      return;
    }
    const { applicant, onboarding, steps } = detail.data;
    document.getElementById("teacherPanelTitle").textContent = applicant.name;
    document.getElementById("teacherPanelEmail").textContent = applicant.email;
    Layout.fillAvatar(document.getElementById("teacherPanelAvatar"), applicant);
    document.getElementById("teacherProgressLink").href = `/applicants/${id}/progress/`;

    // Hiring status: pipeline + employment badges, key facts, then the employment history.
    const hiring = document.getElementById("teacherHiring");
    const badges = el("div", "d-flex flex-wrap align-items-center gap-2");
    badges.append(badge(OnboardingUI.PIPELINE_BADGES, onboarding.status, onboarding.status_label));
    if (onboarding.status === "hired") {
      badges.append(badge(EMPLOYMENT_BADGES, onboarding.employment_status, onboarding.employment_status_label || "Active"));
    }
    if (!applicant.is_active) badges.append(el("span", "badge bg-secondary", "Account inactive"));
    const facts = el("dl", "row small mb-0 mt-2");
    addDetail(facts, "Hired on", onboarding.hired_at ? formatDate(onboarding.hired_at) : "");
    facts.append(el("dt", "col-5 text-muted fw-normal", "Shift"), shiftCell(id, onboarding));
    if (onboarding.status === "hired") {
      addDetail(facts, "Status since", day(onboarding.employment_since));
      if (onboarding.employment_remarks) addDetail(facts, "Remarks", onboarding.employment_remarks);
      if (onboarding.employment_updated_by) addDetail(facts, "Updated by", onboarding.employment_updated_by);
    }
    addDetail(facts, "Onboarding", `${onboarding.completed_steps} of ${onboarding.total_steps} steps completed`);
    const interview = steps.find((row) => row.progress.interview_type_label);
    if (interview) addDetail(facts, interview.step.name, interview.progress.interview_type_label);
    hiring.replaceChildren(badges, facts);

    const history = employment.ok ? employment.data : [];
    document.getElementById("teacherEmploymentHistory").replaceChildren(...history.map((row) => {
      const item = el("li", "border-start border-2 ps-2 mb-2");
      const head = el("div");
      head.append(
        row.old_status_label ? `${row.old_status_label} → ` : "",
        el("strong", "", row.new_status_label),
        el("span", "text-muted", ` · effective ${day(row.effective_date)}`)
      );
      item.append(head);
      if (row.remarks) item.append(el("div", "", row.remarks));
      item.append(el("div", "text-muted", `${row.changed_by || "Someone"} · ${OnboardingUI.formatDateTime(row.changed_at)}`));
      return item;
    }));

    const details = document.getElementById("teacherDetails");
    details.replaceChildren();
    addDetail(details, "Contact", applicant.contact_number);
    addDetail(details, "Registered", formatDate(applicant.date_joined));
    addDetail(details, "Birthdate", day(applicant.birthdate));
    addDetail(details, "Sex", applicant.sex ? applicant.sex[0].toUpperCase() + applicant.sex.slice(1) : "");
    addDetail(details, "Address", applicant.address);
    addDetail(details, "BPO experience", yesNo(applicant.has_bpo_experience));
    addDetail(details, "ESL experience", yesNo(applicant.has_esl_experience));

    TableAllocation.mount(document.getElementById("teacherAllocation"), {
      teacherId: id,
      teacherName: applicant.name,
      onExpired: sessionExpired,
    });

    TeachingAccounts.mount(document.getElementById("teachingAccounts"), {
      applicantId: id,
      addButton: document.getElementById("addTeachingAccount"),
      defaultTeacherName: `Teacher ${applicant.first_name}`.trim(),
      onExpired: sessionExpired,
      onChange: () => load(), // refresh the list's Teaching Account column
    });

    DocumentsUI.mount(document.getElementById("teacherDocuments"), {
      basePath: `/onboarding/applicants/${id}/documents/`,
      onExpired: sessionExpired,
      hiringStepName: steps.length ? steps[steps.length - 1].step.name : undefined,
    });
    document.getElementById("teacherPanelContent").classList.remove("d-none");
  }

  // ------------------------------------------------------------ list

  function messageRow(text) {
    const row = el("tr");
    const cell = el("td", "text-center text-muted small py-4", text);
    cell.colSpan = 7;
    row.append(cell);
    return row;
  }

  function render(data) {
    document.getElementById("teachersCount").textContent = `| ${data.count} total`;
    if (!data.results.length) {
      body.replaceChildren(messageRow("No hired teachers match these filters."));
    } else {
      body.replaceChildren(...data.results.map((teacher) => {
        const info = teacher.onboarding;
        const row = el("tr");
        const progressUrl = `/applicants/${teacher.id}/progress/`;

        const who = el("td");
        const avatar = el("span", "profile-avatar profile-avatar-xs rounded-circle");
        avatar.setAttribute("aria-hidden", "true");
        Layout.fillAvatar(avatar, teacher);
        const link = el("a", "fw-semibold", teacher.name);
        link.href = progressUrl;
        link.addEventListener("click", (event) => {
          if (event.ctrlKey || event.metaKey || event.shiftKey) return; // new tab: full progress page
          event.preventDefault();
          openTeacher(teacher.id);
        });
        const nameBlock = el("div");
        nameBlock.append(link, el("div", "small text-muted", teacher.email));
        const whoRow = el("div", "d-flex align-items-center gap-2");
        whoRow.append(avatar, nameBlock);
        who.append(whoRow);

        const teachingCell = el("td", "small");
        if (teacher.teaching_accounts && teacher.teaching_accounts.length) {
          teacher.teaching_accounts.forEach((account) => {
            const line = el("div", "text-nowrap");
            line.append(el("span", "badge bg-primary me-1", account.esl_type), account.teacher_name);
            if (account.status.toLowerCase() !== "active") {
              line.append(" ", el("span", "badge bg-warning text-dark", account.status));
            }
            teachingCell.append(line);
          });
        } else {
          teachingCell.append(el("span", "text-muted", "Not set"));
        }

        const statusCell = el("td");
        statusCell.append(badge(EMPLOYMENT_BADGES, info.employment_status, info.employment_status_label || "Active"));
        if (info.employment_since) {
          statusCell.append(el("div", "small text-muted", `since ${formatDate(`${info.employment_since}T00:00:00`)}`));
        }

        const remarks = el("td", "small text-muted teacher-remarks", info.employment_remarks || "—");
        if (info.employment_remarks) remarks.title = info.employment_remarks;

        const actions = el("td", "text-end");
        const view = el("button", "btn btn-outline-primary btn-sm text-nowrap", "View");
        view.type = "button";
        view.setAttribute("aria-label", `View profile of ${teacher.name}`);
        view.addEventListener("click", () => openTeacher(teacher.id));
        actions.append(view);

        row.classList.add("teacher-row");
        row.addEventListener("click", (event) => {
          if (event.target.closest("a, button")) return;
          openTeacher(teacher.id);
        });

        row.append(who, teachingCell, el("td", "small", teacher.contact_number || "—"),
          hiredCell(info), statusCell, remarks, actions);
        return row;
      }));
    }
    const first = data.count ? (state.page - 1) * PAGE_SIZE + 1 : 0;
    const last = Math.min(state.page * PAGE_SIZE, data.count);
    document.getElementById("teachersRange").textContent = data.count ? `Showing ${first}–${last} of ${data.count}` : "";
    prev.disabled = !data.previous;
    next.disabled = !data.next;
    prev.parentElement.classList.toggle("disabled", !data.previous);
    next.parentElement.classList.toggle("disabled", !data.next);
  }

  let loadToken = 0;
  async function load() {
    const token = ++loadToken;
    const q = query();
    q.set("page", String(state.page));
    q.set("page_size", String(PAGE_SIZE));
    const { ok, status, data } = await Api.request(`/onboarding/applicants/?${q}`, { auth: true });
    if (token !== loadToken) return; // a newer search is on its way
    if (status === 401) return sessionExpired();
    if (!ok) {
      body.replaceChildren(messageRow("Could not load teachers."));
      Api.showAlert(alertBox, "danger", data.detail || `Could not load teachers (HTTP ${status}).`);
      return;
    }
    Api.hideAlert(alertBox);
    render(data);
  }

  function changed() {
    state.page = 1;
    const url = new URL(window.location.href);
    if (filters.elements.employment.value) url.searchParams.set("employment", filters.elements.employment.value);
    else url.searchParams.delete("employment");
    window.history.replaceState(null, "", url);
    load();
    loadSummary();
  }

  let searchTimer = null;
  filters.elements.search.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(changed, 300);
  });
  filters.elements.employment.addEventListener("change", changed);
  filters.elements.esl_type.addEventListener("change", changed);

  // ESL type filter: filled from the editable list (kept in sync when one is added).
  function fillEslFilter(options) {
    const select = filters.elements.esl_type;
    const keep = select.value || initial.get("esl_type") || "";
    select.replaceChildren(new Option("Any ESL type", ""));
    options.esl_type.forEach((option) => select.append(new Option(option.name, String(option.id))));
    select.value = keep;
  }
  TeachingAccounts.onOptionsChange(fillEslFilter);

  // Shift filter: the same editable list (Graveyard, Dayshift, Part-time, ...).
  function fillShiftFilter(options) {
    const select = filters.elements.shift;
    const keep = select.value || initial.get("shift") || "";
    select.replaceChildren(new Option("Any shift", ""));
    (options.shift || []).forEach((option) => select.append(new Option(option.name, String(option.id))));
    select.value = keep;
  }
  TeachingAccounts.onOptionsChange(fillShiftFilter);
  filters.elements.shift.addEventListener("change", changed);
  TeachingAccounts.options();
  filters.elements.ordering.addEventListener("change", changed);
  filters.addEventListener("submit", (event) => {
    event.preventDefault();
    changed();
  });
  prev.addEventListener("click", () => {
    if (state.page > 1) {
      state.page -= 1;
      load();
    }
  });
  next.addEventListener("click", () => {
    state.page += 1;
    load();
  });

  document.getElementById("teachersExport").addEventListener("click", async (event) => {
    const restore = Api.busy(event.currentTarget, "Exporting...");
    const { ok, status } = await Api.download(`/onboarding/export.csv?${query()}`, "hired-teachers.csv");
    restore();
    if (status === 401) return sessionExpired();
    if (!ok) Api.showAlert(alertBox, "danger", `Could not export (HTTP ${status}).`);
  });

  loadSummary();
  load();
})();
