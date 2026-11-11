/**
 * Shared bits for the CA / PO pages: elements, peso amounts, status badges and
 * a request's one-line description.
 */
(function () {
  "use strict";

  const STATUS_BADGES = { pending: "bg-warning text-dark", accepted: "bg-success", declined: "bg-danger" };
  const KIND_ICONS = { cash_advance: "bi-cash-coin", po_item: "bi-cart" };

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

  function peso(value) {
    if (value === null || value === undefined || value === "") return "";
    return `₱${Number(value).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
  }

  function statusBadge(item) {
    return el("span", `badge ${STATUS_BADGES[item.status] || "bg-secondary"}`, item.status_label);
  }

  function kindLabel(item) {
    const span = el("span", "badge bg-light text-dark border");
    span.append(icon(`${KIND_ICONS[item.kind] || "bi-file-text"} me-1`), item.kind_label);
    return span;
  }

  /** "₱3,000.00" or "USB headset × 3 · est. ₱1,500.00". */
  function describe(item) {
    if (item.kind === "cash_advance") return peso(item.amount);
    const est = item.total ? ` · est. ${peso(item.total)}` : "";
    return `${item.item_name} × ${item.quantity}${est}`;
  }

  window.ApprovalsUI = { el, icon, peso, statusBadge, kindLabel, describe };
})();
