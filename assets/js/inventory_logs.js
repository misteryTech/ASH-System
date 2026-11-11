/**
 * Inventory Logs (/inventory/logs/): every peripheral change (added, edited,
 * deleted, issued, returned, damage reported, replaced, report reviewed), newest
 * first. IT specialists and admins only.
 */
(function () {
  "use strict";

  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  const role = current.user && current.user.role;
  if (!["it_specialist", "admin"].includes(role)) {
    window.location.replace(Api.homeFor(role));
    return;
  }

  const ACTION_BADGES = {
    created: "bg-success",
    updated: "bg-primary",
    deleted: "bg-dark",
    issued: "bg-info text-dark",
    returned: "bg-light text-dark border",
    damaged: "bg-danger",
    replaced: "bg-warning text-dark",
    reviewed: "bg-secondary",
  };
  const PAGE_SIZE = 25;

  const filters = document.getElementById("logFilters");
  const body = document.getElementById("logsBody");
  const prev = document.getElementById("logsPrev");
  const next = document.getElementById("logsNext");
  const state = { page: 1 };

  const initial = new URLSearchParams(window.location.search);
  ["search", "action"].forEach((name) => {
    if (initial.get(name)) filters.elements[name].value = initial.get(name);
  });

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function messageRow(text) {
    const row = el("tr");
    const cell = el("td", "text-center text-muted small py-4", text);
    cell.colSpan = 5;
    row.append(cell);
    return row;
  }

  function render(data) {
    document.getElementById("logsCount").textContent = `| ${data.count} total`;
    if (!data.results.length) {
      body.replaceChildren(messageRow("No log entries match these filters."));
    } else {
      body.replaceChildren(...data.results.map((row) => {
        const tr = el("tr");
        const when = el("td", "small text-nowrap");
        when.append(el("div", "", Api.timeAgo(row.created_at)));
        when.title = new Date(row.created_at).toLocaleString();
        when.append(el("div", "text-muted", new Date(row.created_at).toLocaleDateString()));

        const action = el("td");
        action.append(el("span", `badge ${ACTION_BADGES[row.action] || "bg-secondary"}`, row.action_label));

        const item = el("td", "small");
        const [serial, ...rest] = row.peripheral_label.split(" · ");
        item.append(el("div", "fw-semibold font-monospace", serial), el("div", "", rest.join(" · ")),
          el("div", "text-muted", row.center_name));
        if (row.peripheral === null) item.append(el("div", "text-muted fst-italic", "(deleted)"));

        const details = el("td", "small log-details");
        Object.entries(row.changes || {}).forEach(([field, [from, to]]) => {
          const line = el("div");
          line.append(`${field}: `);
          if (from) line.append(el("span", "text-decoration-line-through text-muted", from), " → ");
          line.append(el("span", "fw-semibold", to || "(empty)"));
          details.append(line);
        });
        if (row.note) details.append(el("div", "fst-italic", row.note));
        if (!details.childNodes.length) details.append(el("span", "text-muted", "—"));

        tr.append(when, action, item, details, el("td", "small", row.actor || "—"));
        return tr;
      }));
    }
    const first = data.count ? (state.page - 1) * PAGE_SIZE + 1 : 0;
    const last = Math.min(state.page * PAGE_SIZE, data.count);
    document.getElementById("logsRange").textContent = data.count ? `Showing ${first}–${last} of ${data.count}` : "";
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
    if (f.action.value) q.set("action", f.action.value);
    const result = await Api.request(`/inventory/logs/?${q}`, { auth: true });
    if (mine !== token) return;
    if (result.status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/inventory/logs/");
      return;
    }
    if (result.status === 403) {
      window.location.replace(Api.homeFor(role));
      return;
    }
    if (!result.ok) {
      body.replaceChildren(messageRow("Could not load the logs."));
      Api.showAlert(document.getElementById("logsAlert"), "danger", `HTTP ${result.status}`);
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
  filters.elements.action.addEventListener("change", changed);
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
