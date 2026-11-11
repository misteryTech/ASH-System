/**
 * Password Requests (HR and admins): lists requests from
 * GET /api/password-requests/?status=&search= and approves/rejects them
 * through a confirmation modal. The API enforces who may review (never IT,
 * never your own request); this page only mirrors it.
 */
(function () {
  "use strict";

  const REVIEWER_ROLES = ["hr", "admin"];
  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  if (current.user && !REVIEWER_ROLES.includes(current.user.role)) {
    window.location.replace(Api.homeFor(current.user.role));
    return;
  }

  const PAGE_SIZE = 10;
  const SOURCE_LABELS = { profile: "Profile", forgot_password: "Forgot password" };

  const alertBox = document.getElementById("requestsAlert");
  const tableBody = document.getElementById("requestsTableBody");
  const countLabel = document.getElementById("requestsCount");
  const rangeLabel = document.getElementById("requestsRange");
  const prevButton = document.getElementById("requestsPrev");
  const nextButton = document.getElementById("requestsNext");
  const filters = document.getElementById("requestsFilters");

  const state = { page: 1, rows: new Map() };

  // ------------------------------------------------------------ helpers

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function messageRow(text) {
    const row = el("tr");
    const cell = el("td", "text-center text-muted small py-4", text);
    cell.colSpan = 8;
    row.append(cell);
    return row;
  }

  function formatDateTime(value) {
    return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  }

  function timeUntil(value) {
    const hours = Math.round((new Date(value).getTime() - Date.now()) / 3600000);
    if (hours <= 0) return "expires soon";
    return hours < 48 ? `expires in ${hours} hr` : `expires in ${Math.round(hours / 24)} days`;
  }

  // ------------------------------------------------------------ list

  function statusCell(request) {
    const cell = el("td", "text-end");
    const isOwn = current.user && request.user.id === current.user.id;

    if (request.status === "pending" && !isOwn) {
      const approve = el("button", "btn btn-success btn-sm me-1", "Approve");
      approve.type = "button";
      approve.addEventListener("click", () => openReview(request, "approve"));
      const reject = el("button", "btn btn-outline-danger btn-sm", "Reject");
      reject.type = "button";
      reject.addEventListener("click", () => openReview(request, "reject"));
      cell.append(approve, reject);
      return cell;
    }

    cell.append(el("span", `badge ${Api.REQUEST_STATUS_BADGES[request.status] || "bg-secondary"}`, request.status_label));
    if (isOwn && request.status === "pending") {
      cell.append(el("div", "small text-muted mt-1", "Your request: another reviewer must handle it"));
    }
    if (request.reviewed_at) {
      const by = request.reviewed_by ? ` by ${request.reviewed_by.name}` : "";
      cell.append(el("div", "small text-muted mt-1", `${Api.timeAgo(request.reviewed_at)}${by}`));
    }
    if (request.review_note) cell.append(el("div", "small fst-italic mt-1", request.review_note));
    return cell;
  }

  function render(data) {
    tableBody.replaceChildren();
    state.rows.clear();
    countLabel.textContent = `| ${data.count} ${filters.elements.status.value === "all" ? "total" : filters.elements.status.value}`;

    if (!data.results.length) {
      tableBody.append(messageRow("No password requests match these filters."));
    }

    data.results.forEach((request) => {
      state.rows.set(request.id, request);
      const row = el("tr");

      const who = el("td");
      who.append(el("div", "fw-semibold", request.user.name));
      who.append(el("span", "badge bg-light text-dark border", Api.ROLE_LABELS[request.user.role] || request.user.role));
      if (!request.user.is_active) who.append(" ", el("span", "badge bg-secondary", "Inactive"));

      const source = el("td");
      source.append(el(
        "span",
        `badge ${request.source === "forgot_password" ? "bg-warning text-dark" : "bg-info text-dark"}`,
        SOURCE_LABELS[request.source] || request.source
      ));

      const submitted = el("td", "small");
      submitted.append(el("div", "", Api.timeAgo(request.created_at)));
      submitted.title = formatDateTime(request.created_at);
      if (request.status === "pending") submitted.append(el("div", "text-muted", timeUntil(request.expires_at)));
      submitted.append(el("div", "text-muted font-monospace", request.reference_code));

      const reason = el("td", "small text-break", request.reason || "—");
      reason.style.maxWidth = "220px";

      const identity = el("td", "small");
      if (request.identity_verified) {
        identity.append(el("i", "bi bi-patch-check-fill text-success me-1"));
        identity.append(request.source === "forgot_password" ? "Birthdate & contact matched" : "Logged in");
      } else {
        identity.append(el("span", "text-muted", "Not verified"));
      }

      row.append(who, el("td", "small", request.user.email), el("td", "small", request.user.contact_number || "—"),
        source, submitted, reason, identity, statusCell(request));
      tableBody.append(row);
    });

    const first = data.count ? (state.page - 1) * PAGE_SIZE + 1 : 0;
    const last = (state.page - 1) * PAGE_SIZE + data.results.length;
    rangeLabel.textContent = data.count ? `Showing ${first}–${last} of ${data.count}` : "";
    prevButton.disabled = !data.previous;
    nextButton.disabled = !data.next;
    prevButton.parentElement.classList.toggle("disabled", !data.previous);
    nextButton.parentElement.classList.toggle("disabled", !data.next);
  }

  let requestId = 0;

  async function load() {
    const query = new URLSearchParams({ page: state.page, page_size: PAGE_SIZE, status: filters.elements.status.value });
    const search = filters.elements.search.value.trim();
    if (search) query.set("search", search);

    const thisRequest = ++requestId;
    const { ok, status, data } = await Api.request(`/password-requests/?${query}`, { auth: true });
    if (thisRequest !== requestId) return; // a newer search is already on its way

    if (status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/password-requests/");
      return;
    }
    if (status === 403) {
      window.location.replace("/dashboard/");
      return;
    }
    if (status === 404 && state.page > 1) {
      state.page = 1;
      load();
      return;
    }
    if (!ok) {
      tableBody.replaceChildren(messageRow("Could not load password requests."));
      Api.showAlert(alertBox, "danger", data.detail || `Could not load password requests (HTTP ${status}).`);
      return;
    }
    render(data);
  }

  // ------------------------------------------------------------ filters & paging

  let searchTimer = null;
  filters.addEventListener("submit", (event) => event.preventDefault());
  filters.elements.search.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.page = 1;
      load();
    }, 300);
  });
  filters.elements.status.addEventListener("change", () => {
    state.page = 1;
    load();
  });
  prevButton.addEventListener("click", () => {
    if (state.page > 1) {
      state.page -= 1;
      load();
    }
  });
  nextButton.addEventListener("click", () => {
    state.page += 1;
    load();
  });

  // ------------------------------------------------------------ review modal

  const modalElement = document.getElementById("reviewModal");
  const reviewForm = document.getElementById("reviewForm");
  const reviewAlert = document.getElementById("reviewAlert");
  const reviewSubmit = document.getElementById("reviewSubmit");
  let reviewing = null; // { request, action }

  function openReview(request, action) {
    reviewing = { request, action };
    Api.hideAlert(reviewAlert);
    Api.clearFieldErrors(reviewForm);
    reviewForm.reset();

    const approving = action === "approve";
    document.getElementById("reviewTitle").textContent = approving ? "Approve password change?" : "Reject password change?";
    document.getElementById("reviewName").textContent =
      `${request.user.name} (${Api.ROLE_LABELS[request.user.role] || request.user.role})`;
    document.getElementById("reviewEmail").textContent = request.user.email;
    document.getElementById("reviewContact").textContent = request.user.contact_number || "—";
    document.getElementById("reviewReference").textContent = request.reference_code;
    document.getElementById("reviewReason").textContent = request.reason || "—";

    const loggedOut = request.source === "forgot_password";
    document.getElementById("reviewIdentityWarning").classList.toggle("d-none", !(approving && loggedOut));
    document.getElementById("reviewIdentityContact").textContent = request.user.contact_number || "their contact number";
    document.getElementById("reviewApproveText").classList.toggle("d-none", !approving);
    document.getElementById("reviewNoteGroup").classList.toggle("d-none", approving);

    reviewSubmit.className = `btn ${approving ? "btn-success" : "btn-danger"}`;
    reviewSubmit.textContent = approving ? "Approve" : "Reject";
    bootstrap.Modal.getOrCreateInstance(modalElement).show();
  }

  reviewForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!reviewing) return;
    Api.hideAlert(reviewAlert);
    const { request, action } = reviewing;

    const restore = Api.busy(reviewSubmit, action === "approve" ? "Approving..." : "Rejecting...");
    const { ok, status, data } = await Api.request(`/password-requests/${request.id}/${action}/`, {
      method: "POST",
      auth: true,
      body: action === "reject" ? { note: reviewForm.elements.note.value.trim() } : {},
    });
    restore();

    if (status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/password-requests/");
      return;
    }
    if (ok) {
      bootstrap.Modal.getOrCreateInstance(modalElement).hide();
      Api.showAlert(
        alertBox,
        action === "approve" ? "success" : "info",
        action === "approve"
          ? `Approved ${request.user.name}'s request (${request.reference_code}). Their password was changed and they were signed out everywhere.`
          : `Rejected ${request.user.name}'s request (${request.reference_code}). Their password was not changed.`
      );
      load();
      if (window.Notifications) window.Notifications.refresh();
      return;
    }
    const unmatched = status === 400 ? Api.showFieldErrors(reviewForm, data) : [data.detail || `HTTP ${status}`];
    Api.showAlert(reviewAlert, "danger", unmatched.join(" ") || "Could not complete the review.");
    load(); // the request may have changed (expired, cancelled, reviewed by someone else)
  });

  modalElement.addEventListener("hidden.bs.modal", () => (reviewing = null));

  load();
})();
