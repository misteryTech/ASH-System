/**
 * Inventory Summary (/inventory/summary/): peripherals per center by
 * condition (status), with tables and issued / in-stock counts, plus a type x
 * condition table for all centers or one. Numbers link to the Inventory page,
 * filtered. Export CSV and Print. IT specialists and admins only.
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

  const STATUS_STYLE = {
    working: { card: "revenue-card", icon: "bi-check-circle", text: "text-success" },
    defective: { card: "customers-card", icon: "bi-x-octagon", text: "text-danger" },
    under_repair: { card: "sales-card", icon: "bi-tools", text: "text-warning" },
    missing: { card: "customers-card", icon: "bi-question-octagon", text: "text-dark" },
    retired: { card: "sales-card", icon: "bi-archive", text: "text-secondary" },
  };

  let data = null;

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

  function percent(part, whole) {
    return whole ? Math.round((part / whole) * 100) : 0;
  }

  /** A count that links to the Inventory list with those filters ("0" stays plain). */
  function countLink(value, params, className) {
    if (!value) return el("span", "text-muted", "0");
    const link = el("a", className || "fw-semibold", String(value));
    link.href = `/inventory/?${new URLSearchParams(params)}`;
    return link;
  }

  function cell(child, className) {
    const td = el("td", className);
    td.append(child);
    return td;
  }

  // ------------------------------------------------------------ cards

  function renderCards() {
    const totals = data.totals;
    const cards = [
      { label: "All Peripherals", value: totals.total, sub: `${totals.issued} issued · ${totals.total - totals.issued} in stock`,
        style: { card: "sales-card", icon: "bi-pc-display-horizontal" }, href: "/inventory/" },
      ...data.statuses.map((s) => ({
        label: s.label,
        value: totals.by_status[s.value],
        sub: `${percent(totals.by_status[s.value], totals.total)}% of all`,
        style: STATUS_STYLE[s.value] || { card: "sales-card", icon: "bi-circle" },
        href: `/inventory/?status=${s.value}`,
      })),
    ];
    document.getElementById("summaryCards").replaceChildren(...cards.map((c) => {
      const col = el("div", "col-xxl-2 col-lg-4 col-md-4 col-6");
      const card = el("a", `card info-card ${c.style.card} mb-0 h-100 text-decoration-none summary-card`);
      card.href = c.href;
      const body = el("div", "card-body pb-3");
      body.append(el("h5", "card-title pb-2", c.label));
      const row = el("div", "d-flex align-items-center");
      const circle = el("div", "card-icon rounded-circle d-flex align-items-center justify-content-center");
      circle.append(icon(c.style.icon));
      const numbers = el("div", "ps-3");
      numbers.append(el("h6", "", String(c.value)), el("span", "small text-muted", c.sub));
      row.append(circle, numbers);
      body.append(row);
      card.append(body);
      col.append(card);
      return col;
    }));
  }

  // ------------------------------------------------------------ per center

  function renderCenters() {
    const head = el("tr");
    head.append(el("th", "text-start", "Center"), el("th", "", "Tables (in use)"), el("th", "", "Total"),
      el("th", "", "Issued"), el("th", "", "In stock"));
    data.statuses.forEach((s) => head.append(el("th", STATUS_STYLE[s.value] ? STATUS_STYLE[s.value].text : "", s.label)));
    document.getElementById("centerHead").replaceChildren(head);

    const body = document.getElementById("centerBody");
    if (!data.centers.length) {
      const row = el("tr");
      const td = el("td", "text-muted small py-4", "No centers yet. Add them in Inventory → Manage centers.");
      td.colSpan = 5 + data.statuses.length;
      row.append(td);
      body.replaceChildren(row);
      document.getElementById("centerFoot").replaceChildren();
      return;
    }
    body.replaceChildren(...data.centers.map((c) => {
      const row = el("tr");
      const name = el("td", "text-start fw-semibold");
      const link = el("a", "", c.name);
      link.href = `/inventory/?center=${c.id}`;
      name.append(link);
      const tables = el("td", "", c.table_count ? `${c.table_count} (${c.tables_in_use})` : "—");
      row.append(
        name,
        tables,
        cell(countLink(c.total, { center: c.id })),
        cell(countLink(c.issued, { center: c.id, assigned: "yes" }, "")),
        cell(countLink(c.in_stock, { center: c.id, assigned: "no" }, ""))
      );
      data.statuses.forEach((s) => row.append(cell(countLink(c.by_status[s.value], { center: c.id, status: s.value }))));
      return row;
    }));

    const t = data.totals;
    const foot = el("tr");
    foot.append(el("td", "text-start", "All centers"), el("td", "", `${t.tables} (${t.tables_in_use})`),
      el("td", "", String(t.total)), el("td", "", String(t.issued)), el("td", "", String(t.total - t.issued)));
    data.statuses.forEach((s) => foot.append(el("td", "", String(t.by_status[s.value]))));
    document.getElementById("centerFoot").replaceChildren(foot);
  }

  // ------------------------------------------------------------ per type

  function renderTypes() {
    const scope = data.types.center;
    document.getElementById("typeScope").textContent = scope ? `| ${scope.name}` : "| all centers";
    const head = el("tr");
    head.append(el("th", "text-start", "Type"), el("th", "", "Total"));
    data.statuses.forEach((s) => head.append(el("th", STATUS_STYLE[s.value] ? STATUS_STYLE[s.value].text : "", s.label)));
    document.getElementById("typeHead").replaceChildren(head);

    const body = document.getElementById("typeBody");
    if (!data.types.rows.length) {
      const row = el("tr");
      const td = el("td", "text-muted small py-4", "No peripherals here yet.");
      td.colSpan = 2 + data.statuses.length;
      row.append(td);
      body.replaceChildren(row);
      return;
    }
    const base = scope ? { center: scope.id } : {};
    body.replaceChildren(...data.types.rows.map((t) => {
      const row = el("tr");
      row.append(el("td", "text-start fw-semibold", t.name), cell(countLink(t.total, { ...base, type: t.id })));
      data.statuses.forEach((s) => row.append(cell(countLink(t.by_status[s.value], { ...base, type: t.id, status: s.value }))));
      return row;
    }));
  }

  // ------------------------------------------------------------ load, export, print

  async function load() {
    const center = document.getElementById("typeCenter").value;
    const result = await Api.request(`/inventory/summary/${center ? `?center=${center}` : ""}`, { auth: true });
    if (result.status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/inventory/summary/");
      return;
    }
    if (result.status === 403) {
      window.location.replace(Api.homeFor(role));
      return;
    }
    if (!result.ok) {
      Api.showAlert(document.getElementById("summaryAlert"), "danger", `Could not load the summary (HTTP ${result.status}).`);
      return;
    }
    data = result.data;
    const select = document.getElementById("typeCenter");
    const keep = select.value;
    select.replaceChildren(new Option("All centers", ""));
    data.centers.forEach((c) => select.append(new Option(c.name, String(c.id))));
    select.value = keep;
    renderCards();
    renderCenters();
    renderTypes();
    document.getElementById("summaryUpdated").textContent = `As of ${new Date().toLocaleString()}`;
  }

  function csvCell(value) {
    const text = String(value ?? "");
    const safe = /^[=+\-@]/.test(text) ? `'${text}` : text; // no spreadsheet formulas
    return /[",\n]/.test(safe) ? `"${safe.replace(/"/g, '""')}"` : safe;
  }

  function exportCsv() {
    if (!data) return;
    const labels = data.statuses.map((s) => s.label);
    const lines = [["Center", "Tables", "Tables in use", "Total", "Issued", "In stock", ...labels]];
    data.centers.forEach((c) => lines.push([c.name, c.table_count, c.tables_in_use, c.total, c.issued, c.in_stock,
      ...data.statuses.map((s) => c.by_status[s.value])]));
    const t = data.totals;
    lines.push(["All centers", t.tables, t.tables_in_use, t.total, t.issued, t.total - t.issued,
      ...data.statuses.map((s) => t.by_status[s.value])]);
    lines.push([]);
    lines.push([`Type (${data.types.center ? data.types.center.name : "all centers"})`, "Total", ...labels]);
    data.types.rows.forEach((r) => lines.push([r.name, r.total, ...data.statuses.map((s) => r.by_status[s.value])]));
    const csv = "﻿" + lines.map((row) => row.map(csvCell).join(",")).join("\r\n");
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const link = el("a");
    link.href = url;
    link.download = `inventory-summary-${new Date().toISOString().slice(0, 10)}.csv`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  document.getElementById("typeCenter").addEventListener("change", load);
  document.getElementById("summaryRefresh").addEventListener("click", load);
  document.getElementById("summaryCsv").addEventListener("click", exportCsv);
  document.getElementById("summaryPrint").addEventListener("click", () => window.print());

  load();
})();
