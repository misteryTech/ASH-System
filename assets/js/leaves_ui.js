/**
 * Shared bits for My Leaves and Leave Requests: status badges, date ranges,
 * and opening a leave's attachment (fetched with the login token, shown in a
 * new tab or downloaded).
 */
(function () {
  "use strict";

  const STATUS_BADGES = {
    pending: "bg-warning text-dark",
    acknowledged: "bg-success",
    not_acknowledged: "bg-danger",
    cancelled: "bg-secondary",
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

  function day(value) {
    return new Date(`${value}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });
  }

  function range(leave) {
    const days = `${leave.days} day${leave.days === 1 ? "" : "s"}`;
    return leave.start_date === leave.end_date ? `${day(leave.start_date)} (${days})` : `${day(leave.start_date)} – ${day(leave.end_date)} (${days})`;
  }

  function statusBadge(leave) {
    return el("span", `badge ${STATUS_BADGES[leave.status] || "bg-secondary"}`, leave.status_label);
  }

  /** A link-style button that downloads the attachment (an <a href> can't send the login token). */
  function attachmentButton(leave) {
    const button = el("button", "btn btn-link btn-sm p-0");
    button.type = "button";
    button.append(icon("bi-paperclip me-1"), leave.attachment_name || "Attachment");
    button.addEventListener("click", async () => {
      const result = await Api.download(`/leaves/requests/${leave.id}/attachment/?download=1`, leave.attachment_name || "attachment");
      if (!result.ok) window.alert(`Could not open the attachment (HTTP ${result.status}).`);
    });
    return button;
  }

  window.LeavesUI = { el, icon, day, range, statusBadge, attachmentButton };
})();
