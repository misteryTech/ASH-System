/**
 * My CA & PO (/my-requests/): request a cash advance or a PO item and follow
 * the admin's decision. Cash advances: everyone working here; PO items: staff.
 */
(function () {
  "use strict";

  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  const { el, peso, statusBadge, kindLabel, describe } = ApprovalsUI;

  const alertBox = document.getElementById("myRequestsAlert");
  const form = document.getElementById("requestForm");
  const f = form.elements;
  const list = document.getElementById("myRequestsList");
  const prev = document.getElementById("myRequestsPrev");
  const next = document.getElementById("myRequestsNext");
  const state = { page: 1, allowed: null };

  const PLACEHOLDERS = {
    cash_advance: "e.g. Transportation and meals until payday",
    po_item: "e.g. Replacement for the broken headset at Table 4",
  };

  function sessionExpired() {
    Api.session.clear();
    Api.goToLogin("expired", "/my-requests/");
  }

  function messages(data, status) {
    return Object.values(data || {}).flat().join(" ") || `HTTP ${status}`;
  }

  const kind = () => form.querySelector('input[name="kind"]:checked').value;

  function syncKind() {
    const k = kind();
    form.querySelectorAll("[data-kind]").forEach((box) => box.classList.toggle("d-none", box.dataset.kind !== k));
    f.reason.placeholder = PLACEHOLDERS[k];
    const rule = state.allowed && state.allowed[k];
    const blocked = rule && !rule.ok;
    const note = document.getElementById("cannotRequest");
    note.textContent = blocked ? rule.message : "";
    note.classList.toggle("d-none", !blocked);
    form.querySelectorAll("[data-kind] input, textarea, #requestSubmit").forEach((node) => (node.disabled = !!blocked));
    syncTotal();
  }

  function syncTotal() {
    const qty = Number(f.quantity.value);
    const cost = f.unit_cost.value === "" ? null : Number(f.unit_cost.value);
    document.getElementById("poTotal").textContent =
      qty > 0 && cost !== null && cost >= 0 ? `Estimated total: ${peso(qty * cost)}` : "";
  }

  form.querySelectorAll('input[name="kind"]').forEach((radio) => radio.addEventListener("change", () => {
    Api.clearFieldErrors(form);
    syncKind();
  }));
  f.quantity.addEventListener("input", syncTotal);
  f.unit_cost.addEventListener("input", syncTotal);
  Api.clearErrorsOnEdit(form);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(alertBox);
    Api.clearFieldErrors(form);
    const k = kind();
    const errors = {};
    const payload = { kind: k, reason: f.reason.value.trim() };
    if (k === "cash_advance") {
      if (!f.amount.value) errors.amount = ["Enter the amount."];
      else if (Number(f.amount.value) <= 0) errors.amount = ["The amount must be more than zero."];
      payload.amount = f.amount.value;
    } else {
      if (!f.item_name.value.trim()) errors.item_name = ["Enter the item."];
      if (!f.quantity.value || Number(f.quantity.value) < 1) errors.quantity = ["Enter the quantity."];
      payload.item_name = f.item_name.value.trim();
      payload.quantity = f.quantity.value ? Number(f.quantity.value) : null;
      payload.unit_cost = f.unit_cost.value === "" ? null : f.unit_cost.value;
    }
    if (!payload.reason) errors.reason = ["Give the reason for the request."];
    if (Object.keys(errors).length) return Api.showFieldErrors(form, errors);

    const restore = Api.busy(document.getElementById("requestSubmit"), "Submitting...");
    const result = await Api.request("/approvals/mine/", { method: "POST", auth: true, body: payload });
    restore();
    if (result.status === 401) return sessionExpired();
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(form, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(alertBox, "danger", unmatched.join(" "));
      return;
    }
    Api.showAlert(alertBox, "success", `${result.data.kind_label} request sent (${describe(result.data)}). An admin will decide it.`);
    ["amount", "item_name", "unit_cost", "reason"].forEach((name) => { f[name].value = ""; });
    f.quantity.value = "1";
    syncTotal();
    state.page = 1;
    load();
  });

  function card(item) {
    const box = el("div", "border rounded p-3 mb-2");
    const head = el("div", "d-flex flex-wrap align-items-start gap-2");
    const title = el("div", "flex-grow-1");
    title.append(kindLabel(item), el("div", "fw-semibold mt-1", describe(item)));
    head.append(title, statusBadge(item));
    box.append(head, el("div", "small mt-2", item.reason));
    if (item.status !== "pending") {
      const reply = el("div", `small mt-2 p-2 rounded ${item.status === "accepted" ? "bg-success-subtle" : "bg-danger-subtle"}`);
      reply.append(el("strong", "", `${item.status_label} by ${item.decided_by || "an admin"}`),
        el("span", "text-muted", ` · ${new Date(item.decided_at).toLocaleString()}`));
      if (item.remark) reply.append(el("div", "mt-1", item.remark));
      box.append(reply);
    }
    box.append(el("div", "small text-muted mt-2", `Sent ${new Date(item.created_at).toLocaleString()}`));
    return box;
  }

  async function load() {
    const result = await Api.request(`/approvals/mine/?page=${state.page}&page_size=10`, { auth: true });
    if (result.status === 401) return sessionExpired();
    if (!result.ok) {
      list.replaceChildren(el("p", "small text-danger", messages(result.data, result.status)));
      return;
    }
    const data = result.data;
    state.allowed = data.allowed;
    // Teachers can't request PO items: start them on Cash Advance and hide the PO choice.
    const poAllowed = data.allowed.po_item.ok;
    document.getElementById("kindPo").disabled = !poAllowed;
    form.querySelector('[aria-label="Request type"]').classList.toggle("d-none", !poAllowed);
    if (!poAllowed) document.getElementById("kindCa").checked = true;
    syncKind();
    document.getElementById("myRequestsCount").textContent = `| ${data.count} total`;
    list.replaceChildren(...(data.results.length ? data.results.map(card)
      : [el("p", "small text-muted mb-0", "You haven't sent any requests yet.")]));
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

  syncKind();
  load();
})();
