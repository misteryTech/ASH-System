/**
 * Damage Reports (/inventory/damage-reports/): reports made from the
 * Inventory page. IT specialists and admins see them; admins review them
 * (Acknowledged / Resolved with a note). Others are sent to their home page.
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
  const isAdmin = role === "admin";

  const REPORT_BADGES = { pending: "bg-warning text-dark", acknowledged: "bg-info text-dark", resolved: "bg-success" };
  const ITEM_BADGES = { defective: "bg-danger", under_repair: "bg-warning text-dark", missing: "bg-dark" };
  const PAGE_SIZE = 20;

  const filters = document.getElementById("reportFilters");
  const body = document.getElementById("reportsBody");
  const alertBox = document.getElementById("reportsAlert");
  const prev = document.getElementById("reportsPrev");
  const next = document.getElementById("reportsNext");
  const state = { page: 1 };

  // Admins land on what needs them: pending reports (?status= in the URL wins).
  const initial = new URLSearchParams(window.location.search);
  filters.elements.status.value = initial.has("status") ? initial.get("status") : (isAdmin ? "pending" : "");
  if (isAdmin) document.getElementById("reportsHelp").append(" Review pending reports with the Review button.");

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function messages(data, status) {
    return Object.values(data || {}).flat().join(" ") || `HTTP ${status}`;
  }

  function leaving(result) {
    if (result.status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/inventory/damage-reports/");
      return true;
    }
    if (result.status === 403) {
      window.location.replace(Api.homeFor(role));
      return true;
    }
    return false;
  }

  function dateTime(value) {
    return value ? new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "";
  }

  function messageRow(text) {
    const row = el("tr");
    const cell = el("td", "text-center text-muted small py-4", text);
    cell.colSpan = 7;
    row.append(cell);
    return row;
  }

  function render(data) {
    document.getElementById("reportsCount").textContent = `| ${data.count} total`;
    if (!data.results.length) {
      body.replaceChildren(messageRow("No damage reports match these filters."));
    } else {
      body.replaceChildren(...data.results.map((r) => {
        const row = el("tr");
        const reported = el("td", "small");
        reported.append(el("div", "", dateTime(r.reported_at)), el("div", "text-muted", r.reported_by ? `by ${r.reported_by}` : ""));

        const item = el("td", "small");
        item.append(el("div", "fw-semibold font-monospace", r.peripheral_label.split(" · ")[0]),
          el("div", "", r.peripheral_label.split(" · ").slice(1).join(" · ")), el("div", "text-muted", r.center_name));

        const who = el("td", "small", r.teacher ? `${r.teacher} · Table ${r.table_number}` : "In stock");
        if (!r.teacher) who.classList.add("text-muted");

        const damage = el("td", "small damage-description");
        damage.append(el("span", `badge ${ITEM_BADGES[r.new_status] || "bg-secondary"} mb-1`, r.new_status_label),
          el("div", "", r.description));

        const replacement = el("td", "small", r.replacement_label || "—");
        if (!r.replacement_label) replacement.classList.add("text-muted");

        const review = el("td", "small");
        review.append(el("span", `badge ${REPORT_BADGES[r.status] || "bg-secondary"}`, r.status_label));
        if (r.admin_note) review.append(el("div", "mt-1", r.admin_note));
        if (r.reviewed_by) review.append(el("div", "text-muted", `${r.reviewed_by}, ${dateTime(r.reviewed_at)}`));

        const actions = el("td", "text-end");
        if (isAdmin && r.status !== "resolved") {
          const button = el("button", "btn btn-outline-primary btn-sm text-nowrap", "Review");
          button.type = "button";
          button.addEventListener("click", () => openReview(r));
          actions.append(button);
        }
        row.append(reported, item, who, damage, replacement, review, actions);
        return row;
      }));
    }
    const first = data.count ? (state.page - 1) * PAGE_SIZE + 1 : 0;
    const last = Math.min(state.page * PAGE_SIZE, data.count);
    document.getElementById("reportsRange").textContent = data.count ? `Showing ${first}–${last} of ${data.count}` : "";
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
    if (f.status.value) q.set("status", f.status.value);
    const result = await Api.request(`/inventory/damage-reports/?${q}`, { auth: true });
    if (mine !== token) return;
    if (leaving(result)) return;
    if (!result.ok) {
      body.replaceChildren(messageRow("Could not load damage reports."));
      Api.showAlert(alertBox, "danger", messages(result.data, result.status));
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

  // ------------------------------------------------------------ review (admins)

  const reviewModalEl = document.getElementById("reviewModal");
  const reviewForm = document.getElementById("reviewForm");
  const reviewAlert = document.getElementById("reviewAlert");
  let reviewing = null;

  function syncNoteHint() {
    document.getElementById("reviewNoteHint").textContent =
      reviewForm.elements.status.value === "resolved" ? "(required: how it was resolved)" : "(optional)";
  }

  function openReview(report) {
    reviewing = report;
    reviewForm.reset();
    Api.hideAlert(reviewAlert);
    Api.clearFieldErrors(reviewForm);
    reviewForm.elements.status.value = report.status === "pending" ? "acknowledged" : "resolved";
    reviewForm.elements.admin_note.value = report.admin_note || "";
    syncNoteHint();
    document.getElementById("reviewSummary").replaceChildren(
      el("div", "fw-semibold", report.peripheral_label),
      el("div", "", `${report.new_status_label}: ${report.description}`),
      el("div", "text-muted", `${report.center_name}${report.teacher ? ` · ${report.teacher}, Table ${report.table_number}` : ""} · reported by ${report.reported_by || "someone"}`)
    );
    bootstrap.Modal.getOrCreateInstance(reviewModalEl).show();
  }

  reviewForm.elements.status.addEventListener("change", syncNoteHint);
  Api.clearErrorsOnEdit(reviewForm);

  reviewForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!reviewing) return;
    Api.hideAlert(reviewAlert);
    Api.clearFieldErrors(reviewForm);
    const f = reviewForm.elements;
    const payload = { status: f.status.value, admin_note: f.admin_note.value.trim() };
    if (payload.status === "resolved" && !payload.admin_note) {
      Api.showFieldErrors(reviewForm, { admin_note: ["Add a note on how it was resolved."] });
      return;
    }
    const restore = Api.busy(document.getElementById("reviewSubmit"), "Saving...");
    const result = await Api.request(`/inventory/damage-reports/${reviewing.id}/`, { method: "PATCH", auth: true, body: payload });
    restore();
    if (result.status === 401) return leaving(result);
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(reviewForm, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(reviewAlert, "danger", unmatched.join(" "));
      return;
    }
    bootstrap.Modal.getOrCreateInstance(reviewModalEl).hide();
    Api.showAlert(alertBox, "success", `Marked ${result.data.peripheral_label} as ${result.data.status_label}.`);
    load();
    if (window.Notifications) window.Notifications.refresh();
  });

  load();
})();
