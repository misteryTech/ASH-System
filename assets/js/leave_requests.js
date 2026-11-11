/**
 * Leave Requests (/leave-requests/): HR and admins verify leave
 * (Acknowledged / Not Acknowledged + response) and manage leave types.
 * Rows you can't verify (your own; HR's or admins' leave for HR) show who does.
 */
(function () {
  "use strict";

  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  const role = current.user && current.user.role;
  if (role !== "hr" && role !== "admin") {
    window.location.replace(Api.homeFor(role));
    return;
  }
  const { el, icon, range, statusBadge, attachmentButton } = LeavesUI;

  const alertBox = document.getElementById("requestsAlert");
  const filters = document.getElementById("requestFilters");
  const body = document.getElementById("requestsBody");
  const prev = document.getElementById("requestsPrev");
  const next = document.getElementById("requestsNext");
  const PAGE_SIZE = 20;
  const state = { page: 1 };

  document.getElementById("requestsHelp").textContent = role === "admin"
    ? "Verify leave filed by anyone except yourself. Another admin verifies your own leave."
    : "Verify leave filed by teachers and IT. Leave filed by HR (including yours) and admins is verified by an admin.";

  const initial = new URLSearchParams(window.location.search);
  filters.elements.status.value = initial.has("status") ? initial.get("status") : "pending";

  function messages(data, status) {
    return Object.values(data || {}).flat().join(" ") || `HTTP ${status}`;
  }

  function leaving(result) {
    if (result.status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/leave-requests/");
      return true;
    }
    return false;
  }

  function messageRow(text) {
    const row = el("tr");
    const cell = el("td", "text-center text-muted small py-4", text);
    cell.colSpan = 5;
    row.append(cell);
    return row;
  }

  function whoVerifies(leave) {
    if (leave.requester.id === current.user.id) return "Your own: another admin verifies it.";
    return "Verified by an admin.";
  }

  // ------------------------------------------------------------ list

  function render(data) {
    document.getElementById("requestsCount").textContent = `| ${data.count} total`;
    if (!data.results.length) {
      body.replaceChildren(messageRow("No leave requests match these filters."));
    } else {
      body.replaceChildren(...data.results.map((leave) => {
        const row = el("tr");
        const who = el("td");
        who.append(el("div", "fw-semibold", leave.requester.name),
          el("div", "small text-muted", `${leave.requester.role_label} · ${leave.requester.email}`),
          el("div", "small text-muted", `Filed ${Api.timeAgo(leave.created_at)}`));

        const what = el("td", "small");
        what.append(el("div", "fw-semibold", leave.leave_type.name), el("div", "", range(leave)));

        const reason = el("td", "small leave-reason");
        reason.append(el("div", "", leave.reason));
        if (leave.has_attachment) reason.append(attachmentButton(leave));

        const statusCell = el("td", "small");
        statusCell.append(statusBadge(leave));
        if (leave.response) statusCell.append(el("div", "mt-1", leave.response));
        if (leave.reviewed_by) statusCell.append(el("div", "text-muted", `${leave.reviewed_by}, ${new Date(leave.reviewed_at).toLocaleString()}`));

        const actions = el("td", "text-end");
        if (leave.can_review) {
          const verify = el("button", "btn btn-primary btn-sm text-nowrap");
          verify.type = "button";
          verify.append(icon("bi-patch-check me-1"), "Verify");
          verify.addEventListener("click", () => openVerify(leave));
          actions.append(verify);
        } else if (leave.status === "pending") {
          actions.append(el("span", "small text-muted", whoVerifies(leave)));
        }
        const history = el("a", "d-block small mt-1 text-nowrap", "History");
        history.href = `/leave-requests/history/?leave=${leave.id}`;
        history.title = "Everything that happened to this request";
        actions.append(history);
        row.append(who, what, reason, statusCell, actions);
        return row;
      }));
    }
    const first = data.count ? (state.page - 1) * PAGE_SIZE + 1 : 0;
    const last = Math.min(state.page * PAGE_SIZE, data.count);
    document.getElementById("requestsRange").textContent = data.count ? `Showing ${first}–${last} of ${data.count}` : "";
    prev.disabled = !data.previous;
    next.disabled = !data.next;
    prev.parentElement.classList.toggle("disabled", !data.previous);
    next.parentElement.classList.toggle("disabled", !data.next);
  }

  let token = 0;
  async function load() {
    const mine = ++token;
    const q = new URLSearchParams({ page: String(state.page), page_size: String(PAGE_SIZE) });
    const f = filters.elements;
    if (f.search.value.trim()) q.set("search", f.search.value.trim());
    if (f.status.value) q.set("status", f.status.value);
    if (f.leave_type.value) q.set("leave_type", f.leave_type.value);
    if (f.mine_to_review.checked) q.set("mine_to_review", "true");
    const result = await Api.request(`/leaves/requests/?${q}`, { auth: true });
    if (mine !== token || leaving(result)) return;
    if (!result.ok) {
      body.replaceChildren(messageRow("Could not load leave requests."));
      Api.showAlert(alertBox, "danger", messages(result.data, result.status));
      return;
    }
    render(result.data);
  }

  function changed() {
    state.page = 1;
    load();
  }

  let timer = null;
  filters.elements.search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(changed, 300);
  });
  ["status", "leave_type", "mine_to_review"].forEach((name) => filters.elements[name].addEventListener("change", changed));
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

  // ------------------------------------------------------------ verify

  const verifyModalEl = document.getElementById("verifyModal");
  const verifyForm = document.getElementById("verifyForm");
  const verifyAlert = document.getElementById("verifyAlert");
  let verifying = null;

  function syncHint() {
    document.getElementById("verifyResponseHint").textContent =
      verifyForm.elements.status.value === "not_acknowledged" ? "(required: why not)" : "(optional)";
  }

  function openVerify(leave) {
    verifying = leave;
    verifyForm.reset();
    Api.hideAlert(verifyAlert);
    Api.clearFieldErrors(verifyForm);
    syncHint();
    document.getElementById("verifyTitle").textContent = `Verify: ${leave.requester.name}`;
    const summary = document.getElementById("verifySummary");
    summary.replaceChildren(el("div", "fw-semibold", `${leave.leave_type.name} · ${range(leave)}`),
      el("div", "", leave.reason));
    if (leave.has_attachment) summary.append(attachmentButton(leave));
    bootstrap.Modal.getOrCreateInstance(verifyModalEl).show();
  }

  verifyForm.addEventListener("change", syncHint);
  Api.clearErrorsOnEdit(verifyForm);

  verifyForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!verifying) return;
    Api.hideAlert(verifyAlert);
    Api.clearFieldErrors(verifyForm);
    const payload = { status: verifyForm.elements.status.value, response: verifyForm.elements.response.value.trim() };
    if (payload.status === "not_acknowledged" && !payload.response) {
      Api.showFieldErrors(verifyForm, { response: ["Give the reason it isn't acknowledged."] });
      return;
    }
    const restore = Api.busy(document.getElementById("verifySubmit"), "Saving...");
    const result = await Api.request(`/leaves/requests/${verifying.id}/`, { method: "PATCH", auth: true, body: payload });
    restore();
    if (leaving(result)) return;
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(verifyForm, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(verifyAlert, "danger", unmatched.join(" "));
      return;
    }
    bootstrap.Modal.getOrCreateInstance(verifyModalEl).hide();
    Api.showAlert(alertBox, "success", `${verifying.requester.name}'s ${verifying.leave_type.name}: ${result.data.status_label}.`);
    load();
    if (window.Notifications) window.Notifications.refresh();
  });

  // ------------------------------------------------------------ leave types

  const typesModalEl = document.getElementById("typesModal");
  const typesAlert = document.getElementById("typesAlert");
  const addTypeForm = document.getElementById("addTypeForm");
  let types = [];

  async function loadTypes() {
    const result = await Api.request("/leaves/types/?all=1", { auth: true });
    if (leaving(result)) return;
    types = result.ok ? result.data : [];
    const select = filters.elements.leave_type;
    const keep = select.value;
    select.replaceChildren(new Option("All types", ""));
    types.forEach((t) => select.append(new Option(t.name, String(t.id))));
    select.value = keep;
  }

  function renderTypes() {
    document.getElementById("typesList").replaceChildren(...types.map((kind) => {
      const item = el("li", `list-group-item${kind.is_active ? "" : " bg-light"}`);
      const row = el("div", "d-flex align-items-center gap-2");
      const name = el("input", "form-control form-control-sm");
      name.value = kind.name;
      name.maxLength = 60;
      name.setAttribute("aria-label", `Name of ${kind.name}`);
      const count = el("span", "badge bg-light text-dark border text-nowrap", `${kind.requests} filed`);
      const switchWrap = el("div", "form-check form-switch mb-0");
      const active = el("input", "form-check-input");
      active.type = "checkbox";
      active.setAttribute("role", "switch");
      active.checked = kind.is_active;
      active.setAttribute("aria-label", `${kind.name} in use`);
      switchWrap.append(active);
      const save = el("button", "btn btn-outline-primary btn-sm");
      save.type = "button";
      save.setAttribute("aria-label", `Save ${kind.name}`);
      save.append(icon("bi-check-lg"));
      const feedback = el("div", "invalid-feedback d-block small");
      save.addEventListener("click", async () => {
        Api.hideAlert(typesAlert);
        name.classList.remove("is-invalid");
        const restore = Api.busy(save, "");
        const result = await Api.request(`/leaves/types/${kind.id}/`, {
          method: "PATCH", auth: true, body: { name: name.value.trim(), is_active: active.checked },
        });
        restore();
        if (leaving(result)) return;
        if (!result.ok) {
          name.classList.add("is-invalid");
          feedback.textContent = messages(result.data, result.status);
          return;
        }
        Api.showAlert(typesAlert, "success", `Saved "${result.data.name}"${result.data.is_active ? "" : " (turned off)"}.`);
        await loadTypes();
        renderTypes();
        addTypeForm.elements.name.focus(); // keep focus in the modal so Esc still closes it
      });
      row.append(name, count, switchWrap, save);
      item.append(row, feedback);
      return item;
    }));
  }

  document.getElementById("leaveTypesButton").addEventListener("click", async () => {
    Api.hideAlert(typesAlert);
    Api.clearFieldErrors(addTypeForm);
    addTypeForm.reset();
    await loadTypes();
    renderTypes();
    bootstrap.Modal.getOrCreateInstance(typesModalEl).show();
  });
  Api.clearErrorsOnEdit(addTypeForm);

  addTypeForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(typesAlert);
    Api.clearFieldErrors(addTypeForm);
    const name = addTypeForm.elements.name.value.trim();
    if (!name) {
      Api.showFieldErrors(addTypeForm, { name: ["Enter the leave type."] });
      return;
    }
    const restore = Api.busy(document.getElementById("addTypeSubmit"), "");
    const result = await Api.request("/leaves/types/", { method: "POST", auth: true, body: { name } });
    restore();
    if (leaving(result)) return;
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(addTypeForm, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(typesAlert, "danger", unmatched.join(" "));
      return;
    }
    addTypeForm.reset();
    Api.showAlert(typesAlert, "success", `Added "${result.data.name}".`);
    await loadTypes();
    renderTypes();
    addTypeForm.elements.name.focus();
  });

  loadTypes();
  load();
})();
