/**
 * CA & PO Requests (/ca-po-requests/), admins only: accept or decline cash
 * advance and PO item requests (never your own).
 */
(function () {
  "use strict";

  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  const role = current.user && current.user.role;
  if (role !== "admin") {
    window.location.replace(Api.homeFor(role));
    return;
  }
  const { el, icon, peso, statusBadge, kindLabel, describe } = ApprovalsUI;
  const PAGE_SIZE = 20;

  const alertBox = document.getElementById("approvalsAlert");
  const filters = document.getElementById("approvalFilters");
  const body = document.getElementById("approvalsBody");
  const prev = document.getElementById("approvalsPrev");
  const next = document.getElementById("approvalsNext");
  const modalEl = document.getElementById("decideModal");
  const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
  const decideForm = document.getElementById("decideForm");
  const state = { page: 1, item: null };

  const initial = new URLSearchParams(window.location.search);
  ["search", "kind", "status"].forEach((name) => {
    if (initial.has(name)) filters.elements[name].value = initial.get(name);
  });

  function messages(data, status) {
    return Object.values(data || {}).flat().join(" ") || `HTTP ${status}`;
  }

  function leaving(result) {
    if (result.status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/ca-po-requests/");
      return true;
    }
    if (result.status === 403 && !result.data?.detail?.includes("own request")) {
      window.location.replace(Api.homeFor(role));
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

  function render(data) {
    document.getElementById("approvalsCount").textContent = `| ${data.count} total`;
    if (!data.results.length) {
      body.replaceChildren(messageRow("No requests match these filters."));
    } else {
      body.replaceChildren(...data.results.map((item) => {
        const row = el("tr");
        const who = el("td");
        who.append(el("div", "fw-semibold", item.requester.name),
          el("div", "small text-muted", `${item.requester.role} · ${item.requester.email}`),
          el("div", "small text-muted", `Sent ${Api.timeAgo(item.created_at)}`));

        const what = el("td", "small");
        what.append(kindLabel(item), el("div", "fw-semibold mt-1", describe(item)));
        if (item.kind === "po_item" && item.unit_cost) what.append(el("div", "text-muted", `${peso(item.unit_cost)} each`));

        const reason = el("td", "small text-break", item.reason);

        const statusCell = el("td", "small");
        statusCell.append(statusBadge(item));
        if (item.remark) statusCell.append(el("div", "mt-1", item.remark));
        if (item.decided_by) statusCell.append(el("div", "text-muted", `${item.decided_by}, ${new Date(item.decided_at).toLocaleString()}`));

        const actions = el("td", "text-end");
        if (item.can_decide) {
          const decide = el("button", "btn btn-primary btn-sm text-nowrap");
          decide.type = "button";
          decide.append(icon("bi-check2-square me-1"), "Decide");
          decide.addEventListener("click", () => openDecide(item));
          actions.append(decide);
        } else if (item.status === "pending") {
          actions.append(el("span", "small text-muted", "Your own: another admin decides it."));
        }
        const history = el("a", "d-block small mt-1 text-nowrap", "History");
        history.href = `/ca-po-requests/history/?request=${item.id}`;
        actions.append(history);
        row.append(who, what, reason, statusCell, actions);
        return row;
      }));
    }
    const first = data.count ? (state.page - 1) * PAGE_SIZE + 1 : 0;
    const last = Math.min(state.page * PAGE_SIZE, data.count);
    document.getElementById("approvalsRange").textContent = data.count ? `Showing ${first}–${last} of ${data.count}` : "";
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
    if (f.kind.value) q.set("kind", f.kind.value);
    if (f.status.value) q.set("status", f.status.value);
    const result = await Api.request(`/approvals/requests/?${q}`, { auth: true });
    if (mine !== token || leaving(result)) return;
    if (!result.ok) {
      body.replaceChildren(messageRow("Could not load the requests."));
      Api.showAlert(alertBox, "danger", messages(result.data, result.status));
      return;
    }
    render(result.data);
  }

  // ------------------------------------------------------------ decide

  function openDecide(item) {
    state.item = item;
    Api.hideAlert(document.getElementById("decideAlert"));
    Api.clearFieldErrors(decideForm);
    decideForm.reset();
    const summary = document.getElementById("decideSummary");
    summary.replaceChildren(el("div", "fw-semibold", `${item.kind_label}: ${describe(item)}`),
      el("div", "text-muted", `${item.requester.name} (${item.requester.role})`), el("div", "mt-1", item.reason));
    modal.show();
  }

  decideForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    const item = state.item;
    if (!item) return;
    const status = decideForm.querySelector('input[name="status"]:checked').value;
    const remark = decideForm.elements.remark.value.trim();
    const restore = Api.busy(document.getElementById("decideSubmit"), "Saving...");
    const result = await Api.request(`/approvals/requests/${item.id}/`, {
      method: "PATCH", auth: true, body: { status, remark },
    });
    restore();
    if (result.status === 401) return leaving(result);
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(decideForm, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(document.getElementById("decideAlert"), "danger", unmatched.join(" "));
      return;
    }
    modal.hide();
    Api.showAlert(alertBox, "success", `${result.data.status_label}: ${item.requester.name}'s ${item.kind_label} request (${describe(item)}).`);
    load();
  });

  // ------------------------------------------------------------ filters and pages

  function changed() {
    state.page = 1;
    load();
  }
  let timer = null;
  filters.elements.search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(changed, 300);
  });
  filters.elements.kind.addEventListener("change", changed);
  filters.elements.status.addEventListener("change", changed);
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

  load();
})();
