/**
 * CA & PO History (/ca-po-requests/history/), admins only: every request
 * submitted, accepted or declined, newest first. ?request=<id> shows one.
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
  const { el, icon, peso } = ApprovalsUI;
  const ACTION_BADGES = { submitted: "bg-primary", accepted: "bg-success", declined: "bg-danger" };
  const KIND_ICONS = { cash_advance: "bi-cash-coin", po_item: "bi-cart" };
  const PAGE_SIZE = 25;

  const filters = document.getElementById("approvalHistoryFilters");
  const f = filters.elements;
  const body = document.getElementById("ahBody");
  const prev = document.getElementById("ahPrev");
  const next = document.getElementById("ahNext");
  const alertBox = document.getElementById("approvalHistoryAlert");
  const state = { page: 1 };

  const initial = new URLSearchParams(window.location.search);
  const scope = /^\d+$/.test(initial.get("request") || "") ? initial.get("request") : null;
  ["search", "kind", "action", "from", "to"].forEach((name) => {
    if (initial.get(name)) f[name].value = initial.get(name);
  });

  function messageRow(text) {
    const row = el("tr");
    const cell = el("td", "text-center text-muted small py-4", text);
    cell.colSpan = 6;
    row.append(cell);
    return row;
  }

  function render(data) {
    document.getElementById("approvalHistoryCount").textContent = `| ${data.count} total`;
    if (scope) {
      const box = document.getElementById("ahScope");
      const first = data.results[0];
      box.replaceChildren(`Showing the history of one request${first ? ` (${first.person.name})` : ""}. `);
      const all = el("a", "alert-link", "Show everything");
      all.href = "/ca-po-requests/history/";
      box.append(all);
      box.classList.remove("d-none");
    }
    if (!data.results.length) {
      body.replaceChildren(messageRow("No history matches these filters."));
    } else {
      body.replaceChildren(...data.results.map((row) => {
        const tr = el("tr");
        const when = el("td", "small text-nowrap");
        when.title = new Date(row.created_at).toLocaleString();
        when.append(el("div", "", Api.timeAgo(row.created_at)),
          el("div", "text-muted", new Date(row.created_at).toLocaleString(undefined, {
            month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit",
          })));

        const action = el("td");
        action.append(el("span", `badge ${ACTION_BADGES[row.action] || "bg-secondary"}`, row.action_label));

        const person = el("td", "small");
        person.append(el("div", "fw-semibold", row.person.name || "—"), el("div", "text-muted", row.person.role));

        const what = el("td", "small");
        const kind = el("div", "text-muted");
        kind.append(icon(`${KIND_ICONS[row.kind] || "bi-file-text"} me-1`), row.kind_label);
        what.append(kind, el("div", "fw-semibold", row.summary));
        if (row.kind === "po_item" && row.total) what.append(el("div", "text-muted", `est. ${peso(row.total)}`));

        const note = el("td", "small text-break", row.note || "—");
        if (!row.note) note.classList.add("text-muted");
        tr.append(when, action, person, what, note, el("td", "small", row.actor || "—"));
        return tr;
      }));
    }
    const first = data.count ? (state.page - 1) * PAGE_SIZE + 1 : 0;
    const last = Math.min(state.page * PAGE_SIZE, data.count);
    document.getElementById("ahRange").textContent = data.count ? `Showing ${first}–${last} of ${data.count}` : "";
    prev.disabled = !data.previous;
    next.disabled = !data.next;
    prev.parentElement.classList.toggle("disabled", !data.previous);
    next.parentElement.classList.toggle("disabled", !data.next);
  }

  function query(extra) {
    const q = new URLSearchParams(extra || {});
    if (scope) q.set("request", scope);
    if (f.search.value.trim()) q.set("search", f.search.value.trim());
    ["kind", "action", "from", "to"].forEach((name) => { if (f[name].value) q.set(name, f[name].value); });
    return q;
  }

  function leaving(result) {
    if (result.status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/ca-po-requests/history/");
      return true;
    }
    if (result.status === 403) {
      window.location.replace(Api.homeFor(role));
      return true;
    }
    return false;
  }

  let token = 0;
  async function load() {
    const mine = ++token;
    Api.hideAlert(alertBox);
    const result = await Api.request(`/approvals/logs/?${query({ page: String(state.page), page_size: String(PAGE_SIZE) })}`,
      { auth: true });
    if (mine !== token || leaving(result)) return;
    if (!result.ok) {
      body.replaceChildren(messageRow("Could not load the history."));
      Api.showAlert(alertBox, "danger", Object.values(result.data || {}).flat().join(" ") || `HTTP ${result.status}`);
      return;
    }
    render(result.data);
  }

  function changed() {
    state.page = 1;
    load();
  }
  let timer = null;
  f.search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(changed, 300);
  });
  ["kind", "action", "from", "to"].forEach((name) => f[name].addEventListener("change", changed));
  filters.addEventListener("submit", (event) => {
    event.preventDefault();
    changed();
  });
  document.getElementById("ahClear").addEventListener("click", () => {
    filters.reset();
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
  document.getElementById("approvalHistoryExport").addEventListener("click", async (event) => {
    const restore = Api.busy(event.currentTarget, "Preparing...");
    const result = await Api.download(`/approvals/logs/?${query({ export: "csv" })}`, "ca-po-history.csv");
    restore();
    if (!result.ok && !leaving(result)) Api.showAlert(alertBox, "danger", `Download failed (HTTP ${result.status}).`);
  });

  load();
})();
