/**
 * Row details for every table: a ⤢ button at the start of each row (and a
 * double-click on the row) opens #rowDetailModal (templates/base/modals.html)
 * with every column of that row as "Heading: value", the row's action
 * buttons, and any extra fields the page put in
 * <template class="row-details"><dt>Label</dt><dd>Value</dd>…</template>
 * inside the <tr>. A row with data-detail-modal="#id" opens that window instead.
 *
 * Skipped: tables marked data-no-details, tables inside a modal, and tables
 * used to fill in a form (select boxes, checkboxes, text areas in the rows).
 * Columns holding an input (e.g. a "labels to print" box) are left out of
 * the window.
 */
(function () {
  "use strict";

  const modalEl = document.getElementById("rowDetailModal");
  if (!modalEl || !window.bootstrap) return;

  const titleEl = modalEl.querySelector("[data-row-title]");
  const fieldsEl = modalEl.querySelector("[data-row-fields]");
  const moreWrap = modalEl.querySelector("[data-row-more-wrap]");
  const moreEl = modalEl.querySelector("[data-row-more]");
  const actionsEl = modalEl.querySelector("[data-row-actions]");
  const INPUT = 'input:not([type="hidden"]), select, textarea';
  const ACTION_HEADINGS = /^(actions?|)$/i;

  function skip(table) {
    if (table.hasAttribute("data-no-details") || table.closest("[data-no-details], .modal")) return true;
    if (!table.tHead || !table.tBodies.length) return true;
    return !!table.tBodies[0].querySelector('select, textarea, input[type="checkbox"], input[type="radio"]');
  }

  function headings(table) {
    const row = table.tHead.rows[table.tHead.rows.length - 1];
    const list = [];
    Array.from(row.cells).forEach((th) => {
      for (let i = 0; i < (th.colSpan || 1); i++) list.push(th.textContent.replace(/\s+/g, " ").trim());
    });
    return list;
  }

  function isPlaceholderRow(tr) {
    return tr.cells.length === 1 && tr.cells[0].colSpan > 1; // "No records found."
  }

  function cloneContent(cell) {
    const dd = document.createElement("dd");
    Array.from(cell.childNodes).forEach((n) => dd.append(n.cloneNode(true)));
    dd.querySelectorAll("[id]").forEach((n) => n.removeAttribute("id"));
    if (!dd.textContent.trim() && !dd.querySelector("img, .badge, i")) dd.textContent = "—";
    return dd;
  }

  function open(table, tr) {
    if (tr.dataset.detailModal) {
      bootstrap.Modal.getOrCreateInstance(document.querySelector(tr.dataset.detailModal)).show();
      return;
    }
    const heads = table._rowHeadings;
    fieldsEl.replaceChildren();
    actionsEl.replaceChildren();
    moreEl.replaceChildren();

    let column = 0;
    let title = tr.dataset.detailTitle || "";
    Array.from(tr.cells).forEach((cell) => {
      const span = cell.colSpan || 1;
      const heading = heads[column] || "";
      column += span;
      if (cell.classList.contains("row-detail-cell")) return;
      if (cell.querySelector(INPUT)) return; // an entry box, not a detail
      const hasControls = cell.querySelector("a.btn, button, form");
      if (hasControls && ACTION_HEADINGS.test(heading)) {
        Array.from(cell.childNodes).forEach((n) => actionsEl.append(n.cloneNode(true)));
        return;
      }
      if (!title) title = cell.textContent.replace(/\s+/g, " ").trim();
      const dt = document.createElement("dt");
      dt.textContent = heading || "—";
      fieldsEl.append(dt, cloneContent(cell));
    });

    const extra = tr.querySelector("template.row-details");
    if (extra) moreEl.append(extra.content.cloneNode(true));
    moreWrap.classList.toggle("d-none", !extra);
    actionsEl.querySelectorAll(".btn-sm").forEach((b) => b.classList.remove("btn-sm"));
    titleEl.textContent = title || "Details";
    bootstrap.Modal.getOrCreateInstance(modalEl).show();
  }

  function setup(table) {
    table._rowHeadings = headings(table);
    const headRows = Array.from(table.tHead.rows);
    const th = document.createElement("th");
    th.className = "row-detail-cell";
    th.rowSpan = headRows.length;
    th.innerHTML = '<span class="visually-hidden">Details</span>';
    headRows[0].insertBefore(th, headRows[0].firstChild);

    const rows = [];
    Array.from(table.tBodies).forEach((body) => rows.push(...body.rows));
    if (table.tFoot) rows.push(...table.tFoot.rows);
    rows.forEach((tr) => {
      if (isPlaceholderRow(tr)) {
        tr.cells[0].colSpan += 1;
        return;
      }
      const td = document.createElement(tr.parentElement === table.tFoot ? "td" : "td");
      td.className = "row-detail-cell";
      if (tr.parentElement !== table.tFoot) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "btn btn-sm btn-light border row-detail-btn";
        button.title = "Show all details";
        button.setAttribute("aria-label", "Show all details");
        button.innerHTML = '<i class="bi bi-arrows-angle-expand"></i>';
        button.addEventListener("click", () => open(table, tr));
        td.append(button);
        tr.addEventListener("dblclick", (e) => {
          if (e.target.closest("a, button, input, select, textarea, label, form")) return;
          open(table, tr);
        });
        tr.classList.add("row-detail-row");
      }
      tr.insertBefore(td, tr.firstChild);
    });
  }

  document.querySelectorAll("#main table").forEach((table) => {
    if (!skip(table)) setup(table);
  });
})();
