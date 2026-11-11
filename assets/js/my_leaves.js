/**
 * My Leaves (/my-leaves/): file a leave (type, dates, reason, optional
 * attachment) and follow its verification by HR or an admin. Everyone working
 * here can file; applicants not yet hired see why they can't.
 */
(function () {
  "use strict";

  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  const role = current.user && current.user.role;
  const { el, icon, range, statusBadge, attachmentButton } = LeavesUI;

  const alertBox = document.getElementById("leavesAlert");
  const form = document.getElementById("leaveForm");
  const list = document.getElementById("leavesList");
  const prev = document.getElementById("leavesPrev");
  const next = document.getElementById("leavesNext");
  const state = { page: 1 };

  document.getElementById("leaveVerifier").textContent =
    role === "hr" || role === "admin"
      ? "Your leave is verified by an admin."
      : "HR or an admin will verify it. You'll see their response here.";

  function sessionExpired() {
    Api.session.clear();
    Api.goToLogin("expired", "/my-leaves/");
  }

  function messages(data, status) {
    return Object.values(data || {}).flat().join(" ") || `HTTP ${status}`;
  }

  // ------------------------------------------------------------ form

  function toInput(date) {
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
  }

  function syncDays() {
    const f = form.elements;
    const box = document.getElementById("leaveDays");
    if (!f.start_date.value || !f.end_date.value) {
      box.textContent = "";
      return;
    }
    const start = new Date(`${f.start_date.value}T00:00:00`);
    const end = new Date(`${f.end_date.value}T00:00:00`);
    const days = Math.round((end - start) / 86400000) + 1;
    box.textContent = days > 0 ? `${days} day${days === 1 ? "" : "s"} of leave` : "";
  }

  async function loadTypes() {
    const result = await Api.request("/leaves/types/", { auth: true });
    if (result.status === 401) return sessionExpired();
    const select = form.elements.leave_type;
    select.replaceChildren(new Option("Choose a leave type...", ""));
    (result.ok ? result.data : []).forEach((t) => select.append(new Option(t.name, String(t.id))));
    const sick = (result.ok ? result.data : []).find((t) => t.name.toLowerCase() === "sick leave");
    if (sick) select.value = String(sick.id);
  }

  const today = toInput(new Date());
  form.elements.start_date.value = today;
  form.elements.end_date.value = today;
  form.elements.start_date.addEventListener("change", () => {
    if (!form.elements.end_date.value || form.elements.end_date.value < form.elements.start_date.value) {
      form.elements.end_date.value = form.elements.start_date.value;
    }
    form.elements.end_date.min = form.elements.start_date.value;
    syncDays();
  });
  form.elements.end_date.addEventListener("change", syncDays);
  syncDays();
  Api.clearErrorsOnEdit(form);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(alertBox);
    Api.clearFieldErrors(form);
    const f = form.elements;
    const errors = {};
    if (!f.leave_type.value) errors.leave_type = ["Choose the leave type."];
    if (!f.start_date.value) errors.start_date = ["Choose the first day of leave."];
    if (!f.end_date.value) errors.end_date = ["Choose the last day of leave."];
    if (f.start_date.value && f.end_date.value && f.end_date.value < f.start_date.value) {
      errors.end_date = ["The last day can't be before the first day."];
    }
    if (!f.reason.value.trim()) errors.reason = ["Give the reason for your leave."];
    const file = f.attachment.files[0];
    if (file && file.size > 10 * 1024 * 1024) errors.attachment = ["The file must be 10 MB or smaller."];
    if (Object.keys(errors).length) {
      Api.showFieldErrors(form, errors);
      return;
    }
    const body = new FormData();
    ["leave_type", "start_date", "end_date"].forEach((name) => body.append(name, f[name].value));
    body.append("reason", f.reason.value.trim());
    if (file) body.append("attachment", file);
    const restore = Api.busy(document.getElementById("leaveSubmit"), "Submitting...");
    const result = await Api.request("/leaves/mine/", { method: "POST", auth: true, body });
    restore();
    if (result.status === 401) return sessionExpired();
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(form, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(alertBox, "danger", unmatched.join(" "));
      return;
    }
    Api.showAlert(alertBox, "success",
      `${result.data.leave_type.name} filed for ${range(result.data)}. It's waiting for verification.`);
    f.reason.value = "";
    f.attachment.value = "";
    state.page = 1;
    load();
  });

  // ------------------------------------------------------------ my requests

  function card(leave) {
    const item = el("div", "border rounded p-3 mb-2 leave-item");
    const head = el("div", "d-flex flex-wrap align-items-start gap-2");
    const title = el("div", "flex-grow-1");
    title.append(el("div", "fw-semibold", leave.leave_type.name), el("div", "small text-muted", range(leave)));
    head.append(title, statusBadge(leave));
    item.append(head, el("div", "small mt-2", leave.reason));
    if (leave.has_attachment) item.append(attachmentButton(leave));
    if (leave.status === "acknowledged" || leave.status === "not_acknowledged") {
      const reply = el("div", `small mt-2 p-2 rounded ${leave.status === "acknowledged" ? "bg-success-subtle" : "bg-danger-subtle"}`);
      reply.append(el("strong", "", `${leave.status_label} by ${leave.reviewed_by || "HR"}`),
        el("span", "text-muted", ` · ${new Date(leave.reviewed_at).toLocaleString()}`));
      if (leave.response) reply.append(el("div", "mt-1", leave.response));
      item.append(reply);
    }
    const foot = el("div", "d-flex align-items-center justify-content-between mt-2");
    foot.append(el("span", "small text-muted", `Filed ${new Date(leave.created_at).toLocaleString()}`));
    if (leave.status === "pending") {
      const cancel = el("button", "btn btn-outline-secondary btn-sm");
      cancel.type = "button";
      cancel.append(icon("bi-x-circle me-1"), "Cancel");
      cancel.addEventListener("click", async () => {
        if (!window.confirm(`Cancel this ${leave.leave_type.name}?`)) return;
        const restore = Api.busy(cancel, "");
        const result = await Api.request(`/leaves/mine/${leave.id}/cancel/`, { method: "POST", auth: true });
        restore();
        if (result.status === 401) return sessionExpired();
        if (!result.ok) return Api.showAlert(alertBox, "danger", messages(result.data, result.status));
        Api.showAlert(alertBox, "success", "Leave request cancelled.");
        load();
      });
      foot.append(cancel);
    }
    item.append(foot);
    return item;
  }

  async function load() {
    const result = await Api.request(`/leaves/mine/?page=${state.page}&page_size=10`, { auth: true });
    if (result.status === 401) return sessionExpired();
    if (!result.ok) {
      list.replaceChildren(el("p", "small text-danger", messages(result.data, result.status)));
      return;
    }
    const data = result.data;
    const cannot = document.getElementById("cannotFile");
    cannot.classList.toggle("d-none", data.can_file);
    cannot.textContent = data.message || "";
    form.querySelectorAll("input, select, textarea, button").forEach((node) => (node.disabled = !data.can_file));
    document.getElementById("leavesCount").textContent = `| ${data.count} total`;
    list.replaceChildren(...(data.results.length ? data.results.map(card)
      : [el("p", "small text-muted mb-0", "You haven't filed any leave yet.")]));
    prev.disabled = !data.previous;
    next.disabled = !data.next;
    prev.parentElement.classList.toggle("disabled", !data.previous);
    next.parentElement.classList.toggle("disabled", !data.next);
  }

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

  loadTypes();
  load();
})();
