/**
 * My Table & Equipment (/my-equipment/): the logged-in teacher's table and the
 * peripherals issued to it, read-only (GET /api/inventory/allocations/me/).
 * Applicants only; staff are sent to their home page.
 */
(function () {
  "use strict";

  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  const role = current.user && current.user.role;
  if (role !== "applicant") {
    window.location.replace(Api.homeFor(role));
    return;
  }

  const STATUS_BADGES = {
    working: "bg-success",
    defective: "bg-danger",
    under_repair: "bg-warning text-dark",
    missing: "bg-dark",
    retired: "bg-secondary",
  };

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function icon(name) {
    const i = el("i", `bi ${name}`);
    i.setAttribute("aria-hidden", "true");
    return i;
  }

  function formatDate(value) {
    return value ? new Date(value).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "";
  }

  function messageRow(text) {
    const row = el("tr");
    const cell = el("td", "text-center text-muted small py-4", text);
    cell.colSpan = 4;
    row.append(cell);
    return row;
  }

  function render(data) {
    const table = document.getElementById("myTable");
    const body = document.getElementById("equipmentBody");
    const mine = data.current;

    if (mine) {
      const where = el("div", "d-flex align-items-center gap-3");
      const badge = el("div", "my-table-number rounded-3 text-center");
      badge.append(el("div", "small", "Table"), el("div", "fs-2 fw-bold lh-1", String(mine.table_number)));
      const text = el("div");
      const center = el("div", "fw-semibold fs-5");
      center.append(icon("bi-geo-alt text-primary me-1"), mine.center);
      text.append(center, el("div", "small text-muted", `Allocated ${formatDate(mine.assigned_at)}`));
      where.append(badge, text);
      table.replaceChildren(where);

      document.getElementById("equipmentCount").textContent = `| ${mine.peripherals.length} item${mine.peripherals.length === 1 ? "" : "s"}`;
      if (mine.peripherals.length) {
        body.replaceChildren(...mine.peripherals.map((p) => {
          const row = el("tr");
          const status = el("td");
          status.append(el("span", `badge ${STATUS_BADGES[p.status] || "bg-secondary"}`, p.status_label));
          row.append(
            el("td", "small", p.type_label),
            el("td", "", p.name),
            el("td", "font-monospace small fw-semibold text-nowrap", p.serial_number),
            status
          );
          return row;
        }));
      } else {
        body.replaceChildren(messageRow("No peripherals have been issued to your table yet."));
      }
    } else {
      table.replaceChildren(el("p", "text-muted mb-0",
        "You don't have a table yet. HR or IT will allocate one when you're launched."));
      document.getElementById("equipmentCount").textContent = "";
      body.replaceChildren(messageRow("No peripherals deployed to you yet."));
    }

    const pastCard = document.getElementById("pastTablesCard");
    pastCard.classList.toggle("d-none", !data.history.length);
    document.getElementById("pastTables").replaceChildren(...data.history.map((h) => {
      const item = el("li", "border-start border-2 ps-2 mb-2");
      item.append(el("div", "fw-semibold", `${h.center} · Table ${h.table_number}`),
        el("div", "text-muted", `${formatDate(h.assigned_at)} – ${formatDate(h.released_at)}`));
      return item;
    }));
  }

  (async () => {
    const result = await Api.request("/inventory/allocations/me/", { auth: true });
    document.getElementById("equipmentLoading").classList.add("d-none");
    if (result.status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/my-equipment/");
      return;
    }
    if (!result.ok) {
      Api.showAlert(document.getElementById("equipmentAlert"), "danger",
        `Your table and equipment aren't available right now. ${result.data.detail || `HTTP ${result.status}`}`);
      return;
    }
    render(result.data);
    document.getElementById("equipmentContent").classList.remove("d-none");
  })();
})();
