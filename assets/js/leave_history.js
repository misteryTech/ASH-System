/**
 * Leave History (/leave-requests/history/): every leave action, newest first,
 * for HR and admins to monitor. ?leave=<id> or ?person=<id> narrows it to one
 * request or one person (linked from Leave Requests).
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

  const ACTION_BADGES = {
    filed: "bg-primary",
    acknowledged: "bg-success",
    not_acknowledged: "bg-danger",
    cancelled: "bg-secondary",
    type_added: "bg-info text-dark",
    type_changed: "bg-light text-dark border",
  };
  const PAGE_SIZE = 25;

  const filters = document.getElementById("historyFilters");
  const f = filters.elements;
  const body = document.getElementById("historyBody");
  const prev = document.getElementById("historyPrev");
  const next = document.getElementById("historyNext");
  const alertBox = document.getElementById("historyAlert");
  const state = { page: 1 };

  const initial = new URLSearchParams(window.location.search);
  const scope = {};
  ["leave", "person"].forEach((name) => {
    if (/^\d+$/.test(initial.get(name) || "")) scope[name] = initial.get(name);
  });
  ["search", "action", "from", "to"].forEach((name) => {
    if (initial.get(name)) f[name].value = initial.get(name);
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
    cell.colSpan = 6;
    row.append(cell);
    return row;
  }

  const day = (value) =>
    new Date(`${value}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });

  function showScope(rows) {
    const box = document.getElementById("historyScope");
    if (!scope.leave && !scope.person) return;
    const first = rows.find((r) => r.person) || null;
    const who = first && first.person ? first.person.name : "this person";
    box.replaceChildren(scope.leave ? `Showing the history of one leave request (${who}). ` : `Showing ${who}'s leave history. `);
    const all = el("a", "alert-link", "Show everyone");
    all.href = "/leave-requests/history/";
    box.append(all);
    box.classList.remove("d-none");
  }

  function render(data) {
    document.getElementById("historyCount").textContent = `| ${data.count} total`;
    showScope(data.results);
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
        if (row.person) {
          const link = el("a", "fw-semibold", row.person.name);
          link.href = row.person.id ? `/leave-requests/history/?person=${row.person.id}` : "#";
          link.title = "This person's leave history";
          person.append(link, el("div", "text-muted", row.person.role));
        } else {
          person.append(el("span", "text-muted", "—"));
        }

        const leave = el("td", "small");
        leave.append(el("div", "fw-semibold", row.leave_type || "—"));
        if (row.start_date) {
          const range = row.start_date === row.end_date ? day(row.start_date) : `${day(row.start_date)} – ${day(row.end_date)}`;
          leave.append(el("div", "text-muted", `${range} (${row.days} day${row.days === 1 ? "" : "s"})`));
        }

        const note = el("td", "small text-break", row.note || "—");
        if (!row.note) note.classList.add("text-muted");

        tr.append(when, action, person, leave, note, el("td", "small", row.actor || "—"));
        return tr;
      }));
    }
    const first = data.count ? (state.page - 1) * PAGE_SIZE + 1 : 0;
    const last = Math.min(state.page * PAGE_SIZE, data.count);
    document.getElementById("historyRange").textContent = data.count ? `Showing ${first}–${last} of ${data.count}` : "";
    prev.disabled = !data.previous;
    next.disabled = !data.next;
    prev.parentElement.classList.toggle("disabled", !data.previous);
    next.parentElement.classList.toggle("disabled", !data.next);
  }

  function query(extra) {
    const q = new URLSearchParams(extra || {});
    Object.entries(scope).forEach(([k, v]) => q.set(k, v));
    if (f.search.value.trim()) q.set("search", f.search.value.trim());
    ["action", "from", "to"].forEach((name) => { if (f[name].value) q.set(name, f[name].value); });
    return q;
  }

  function leaving(result) {
    if (result.status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/leave-requests/history/");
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
    const result = await Api.request(`/leaves/logs/?${query({ page: String(state.page), page_size: String(PAGE_SIZE) })}`,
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
  ["action", "from", "to"].forEach((name) => f[name].addEventListener("change", changed));
  filters.addEventListener("submit", (event) => {
    event.preventDefault();
    changed();
  });
  document.getElementById("historyClear").addEventListener("click", () => {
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
  document.getElementById("historyExport").addEventListener("click", async (event) => {
    const restore = Api.busy(event.currentTarget, "Preparing...");
    const result = await Api.download(`/leaves/logs/?${query({ export: "csv" })}`, "leave-history.csv");
    restore();
    if (!result.ok && !leaving(result)) Api.showAlert(alertBox, "danger", `Download failed (HTTP ${result.status}).`);
  });

  load();
})();
