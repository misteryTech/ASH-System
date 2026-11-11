/**
 * Header bell for staff: new applicant registrations since the user last
 * marked them as read, plus (HR/admin) password change requests waiting for
 * review. Polls GET /api/dashboard/notifications/ every minute and keeps the
 * sidebar's Password Requests badge in sync.
 * Other scripts can listen for the "cleveroaks:notifications" event, or call
 * Notifications.markAllRead().
 */
(function () {
  "use strict";

  const current = Api.session.get();
  if (!current || !current.user || current.user.role === "applicant") return;

  const POLL_MS = 60 * 1000;
  const FIRST_VISIT_DAYS = 7; // on first visit, registrations from the past week count as new
  const SHOW_ITEMS = 5;
  const storageKey = `cleveroaks.notifications.lastSeen.${current.user.id}`;

  const badge = document.getElementById("notificationsBadge");
  const summary = document.getElementById("notificationsSummary");
  const markReadLink = document.getElementById("notificationsMarkRead");
  const empty = document.getElementById("notificationsEmpty");
  const footer = document.getElementById("notificationsFooter");
  const menu = document.getElementById("notificationsMenu");

  // Pending password requests: on the sidebar link and on its (collapsible) Requests group.
  const sidebarBadges = document.querySelectorAll('[data-badge="password-requests"]');
  // Pending inventory damage reports (admins): on the Damage Reports sidebar link.
  const damageBadges = document.querySelectorAll('[data-badge="damage-reports"]');
  // Pending leave requests this HR / admin can verify.
  const leaveBadges = document.querySelectorAll('[data-badge="leave-requests"]');
  // Pending CA / PO requests (admins).
  const approvalBadges = document.querySelectorAll('[data-badge="ca-po-requests"]');

  // passwordRequests is null for roles that can't review them (IT).
  const state = { unread: 0, items: [], passwordRequests: null, onboarding: null, lastSeen: readLastSeen() };

  function readLastSeen() {
    try {
      const saved = localStorage.getItem(storageKey);
      if (saved) return saved;
    } catch (err) {
      // Storage unavailable; fall through to the default.
    }
    return new Date(Date.now() - FIRST_VISIT_DAYS * 24 * 60 * 60 * 1000).toISOString();
  }

  function saveLastSeen(iso) {
    state.lastSeen = iso;
    try {
      localStorage.setItem(storageKey, iso);
    } catch (err) {
      // Not persisted; the in-memory value still applies to this page.
    }
  }

  function isNew(item) {
    return new Date(item.registered_at) > new Date(state.lastSeen);
  }

  function render() {
    menu.querySelectorAll("[data-notification]").forEach((el) => el.remove());

    const pending = state.passwordRequests ? state.passwordRequests.pending : 0;
    const scheduledToday = state.onboarding ? state.onboarding.scheduled_today : 0;
    const stuck = state.onboarding ? state.onboarding.stuck : 0;
    const damage = state.damageReports ? state.damageReports.pending : 0;
    const leaves = state.leaveRequests ? state.leaveRequests.pending : 0;
    const approvals = state.caPoRequests ? state.caPoRequests.pending : 0;
    const total = state.unread + pending + scheduledToday + stuck + damage + leaves + approvals;
    badge.textContent = total > 99 ? "99+" : String(total);
    badge.classList.toggle("d-none", total === 0);
    const parts = [];
    if (state.unread) parts.push(`${state.unread} new registration${state.unread === 1 ? "" : "s"}`);
    if (pending) parts.push(`${pending} password request${pending === 1 ? "" : "s"} to review`);
    if (scheduledToday) parts.push(`${scheduledToday} onboarding step${scheduledToday === 1 ? "" : "s"} today`);
    if (stuck) parts.push(`${stuck} stuck`);
    if (damage) parts.push(`${damage} damage report${damage === 1 ? "" : "s"}`);
    if (leaves) parts.push(`${leaves} leave request${leaves === 1 ? "" : "s"}`);
    if (approvals) parts.push(`${approvals} CA/PO request${approvals === 1 ? "" : "s"}`);
    summary.textContent = parts.length ? parts.join(" · ") : "No new notifications";
    markReadLink.classList.toggle("d-none", state.unread === 0);
    empty.classList.toggle("d-none",
      state.items.length > 0 || pending + scheduledToday + stuck + damage + leaves + approvals > 0);

    approvalBadges.forEach((badgeEl) => {
      badgeEl.textContent = approvals > 99 ? "99+" : String(approvals);
      badgeEl.classList.toggle("d-none", approvals === 0);
    });
    if (approvals) {
      const newest = state.caPoRequests.newest;
      addEntry(
        "bi-cash-coin text-warning",
        `${approvals} CA/PO request${approvals === 1 ? "" : "s"} to decide`,
        "/ca-po-requests/?status=pending",
        newest ? `${newest.name}: ${newest.kind}, ${newest.summary}` : "",
        newest ? Api.timeAgo(newest.created_at) : ""
      );
    }

    leaveBadges.forEach((badgeEl) => {
      badgeEl.textContent = leaves > 99 ? "99+" : String(leaves);
      badgeEl.classList.toggle("d-none", leaves === 0);
    });
    if (leaves) {
      const newest = state.leaveRequests.newest;
      addEntry(
        "bi-calendar2-check text-warning",
        `${leaves} leave request${leaves === 1 ? "" : "s"} to verify`,
        "/leave-requests/?status=pending",
        newest ? `${newest.name}: ${newest.leave_type}` : "",
        newest ? Api.timeAgo(newest.created_at) : ""
      );
    }

    damageBadges.forEach((badgeEl) => {
      badgeEl.textContent = damage > 99 ? "99+" : String(damage);
      badgeEl.classList.toggle("d-none", damage === 0);
    });
    if (damage) {
      const newest = state.damageReports.newest;
      addEntry(
        "bi-exclamation-octagon text-danger",
        `${damage} damage report${damage === 1 ? "" : "s"} to review`,
        "/inventory/damage-reports/?status=pending",
        newest ? `${newest.peripheral} (${newest.center})` : "",
        newest ? Api.timeAgo(newest.reported_at) : ""
      );
    }

    if (scheduledToday) {
      const first = state.onboarding.scheduled_items[0];
      addEntry(
        "bi-calendar-check text-info",
        `${scheduledToday} onboarding step${scheduledToday === 1 ? "" : "s"} scheduled today`,
        "/onboarding/",
        first ? `${first.name}: ${first.step}` : "",
        first ? new Date(first.scheduled_at).toLocaleTimeString(undefined, { timeStyle: "short" }) : ""
      );
    }
    if (stuck) {
      addEntry(
        "bi-hourglass-bottom text-danger",
        `${stuck} applicant${stuck === 1 ? "" : "s"} stuck for 7+ days`,
        "/onboarding/?stuck=true",
        "Same onboarding step for more than a week",
        ""
      );
    }

    sidebarBadges.forEach((sidebarBadge) => {
      sidebarBadge.textContent = pending > 99 ? "99+" : String(pending);
      sidebarBadge.classList.toggle("d-none", pending === 0);
    });

    if (pending) {
      const newest = state.passwordRequests.items[0];
      addEntry(
        "bi-key text-warning",
        `${pending} password request${pending === 1 ? "" : "s"} waiting`,
        "/password-requests/",
        newest ? `Newest: ${newest.name} (${newest.email})` : "",
        newest ? Api.timeAgo(newest.created_at) : ""
      );
    }

    state.items.slice(0, SHOW_ITEMS).forEach((item) => {
      const li = document.createElement("li");
      li.className = "notification-item";
      li.dataset.notification = "";

      const icon = document.createElement("i");
      icon.className = `bi bi-person-plus ${isNew(item) ? "text-primary" : "text-secondary"}`;

      const body = document.createElement("div");
      const name = document.createElement("h4");
      name.textContent = item.name;
      if (isNew(item)) {
        const tag = document.createElement("span");
        tag.className = "badge bg-primary ms-2";
        tag.textContent = "New";
        name.append(tag);
      }
      const what = document.createElement("p");
      what.textContent = `Registered as an applicant · ${item.email}`;
      const when = document.createElement("p");
      when.textContent = Api.timeAgo(item.registered_at);
      body.append(name, what, when);
      li.append(icon, body);

      const divider = document.createElement("li");
      divider.dataset.notification = "";
      divider.innerHTML = '<hr class="dropdown-divider">';

      menu.insertBefore(li, footer);
      menu.insertBefore(divider, footer);
    });

    document.dispatchEvent(new CustomEvent("cleveroaks:notifications", { detail: { ...state } }));
  }

  /** A linked entry above the registrations (password requests, onboarding). */
  function addEntry(iconClass, title, href, line1, line2) {
    const li = document.createElement("li");
    li.className = "notification-item";
    li.dataset.notification = "";
    const icon = document.createElement("i");
    icon.className = `bi ${iconClass}`;
    const body = document.createElement("div");
    const heading = document.createElement("h4");
    const link = document.createElement("a");
    link.href = href;
    link.textContent = title;
    heading.append(link);
    const p1 = document.createElement("p");
    p1.textContent = line1;
    const p2 = document.createElement("p");
    p2.textContent = line2;
    body.append(heading, p1, p2);
    li.append(icon, body);
    const divider = document.createElement("li");
    divider.dataset.notification = "";
    divider.innerHTML = '<hr class="dropdown-divider">';
    menu.insertBefore(li, footer);
    menu.insertBefore(divider, footer);
  }

  async function refresh() {
    const query = new URLSearchParams({ since: state.lastSeen });
    const { ok, data } = await Api.request(`/dashboard/notifications/?${query}`, { auth: true });
    if (!ok) return;
    state.unread = data.unread;
    state.items = data.items;
    state.passwordRequests = data.password_requests || null;
    state.onboarding = data.onboarding || null;
    state.damageReports = data.damage_reports || null;
    state.leaveRequests = data.leave_requests || null;
    state.caPoRequests = data.ca_po_requests || null;
    render();
  }

  function markAllRead() {
    // Use the newest registration's server timestamp, so a wrong local clock
    // can't hide or repeat notifications.
    saveLastSeen(state.items.length ? state.items[0].registered_at : new Date().toISOString());
    state.unread = 0;
    render();
  }

  markReadLink.addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation(); // keep the dropdown open
    markAllRead();
  });

  refresh();
  setInterval(refresh, POLL_MS);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") refresh();
  });

  window.Notifications = { refresh, markAllRead, state };
})();
