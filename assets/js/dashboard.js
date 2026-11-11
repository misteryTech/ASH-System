/**
 * Staff dashboard: applicant stats, registrations chart, recent applicants,
 * recent activity, screening answers and the heads-up banner for new
 * registrations. (Staff accounts are created on /staff/, see staff.js.)
 * layout.js handles the login check and header; notifications.js the bell.
 */
(function () {
  "use strict";

  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login

  if (current.user && current.user.role === "applicant") {
    window.location.replace(Api.homeFor("applicant"));
    return;
  }

  const ACTIVITY_COLORS = {
    registration: "text-primary",
    account_created: "text-success",
    role_change: "text-warning",
    password_request_approved: "text-info",
    password_request_rejected: "text-danger",
    onboarding: "text-success",
    announcement: "text-info",
  };

  let chart = null;

  // ------------------------------------------------------------ helpers

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function yesNo(answer) {
    if (answer === true) return el("span", "badge bg-success", "Yes");
    if (answer === false) return el("span", "badge bg-secondary", "No");
    return el("span", "text-muted small", "—");
  }

  // ------------------------------------------------------------ rendering

  function renderStats(stats) {
    document.querySelectorAll("[data-stat]").forEach((node) => {
      node.textContent = stats[node.dataset.stat] ?? "–";
    });
  }

  function renderChart(days) {
    const target = document.getElementById("registrationsChart");
    const data = days.map((day) => ({ x: day.date, y: day.count }));
    if (typeof ApexCharts === "undefined") {
      target.textContent = "Chart library not loaded.";
      return;
    }
    if (chart) {
      chart.updateSeries([{ name: "Registrations", data }]);
      return;
    }
    chart = new ApexCharts(target, {
      series: [{ name: "Registrations", data }],
      chart: { type: "area", height: 300, toolbar: { show: false }, zoom: { enabled: false } },
      colors: ["#4154f1"],
      dataLabels: { enabled: false },
      stroke: { curve: "smooth", width: 2 },
      fill: { type: "gradient", gradient: { shadeIntensity: 1, opacityFrom: 0.3, opacityTo: 0.4, stops: [0, 90, 100] } },
      markers: { size: 4 },
      xaxis: { type: "datetime", labels: { datetimeUTC: false, format: "MMM dd" } },
      yaxis: { min: 0, forceNiceScale: true, labels: { formatter: (value) => Math.round(value) } },
      tooltip: { x: { format: "MMM dd, yyyy" } },
    });
    chart.render();
  }

  function renderRecentApplicants(applicants) {
    const body = document.getElementById("recentApplicantsBody");
    body.replaceChildren();
    if (!applicants.length) {
      const row = el("tr");
      const cell = el("td", "text-center text-muted small", "No applicants have registered yet.");
      cell.colSpan = 6;
      row.append(cell);
      body.append(row);
      return;
    }
    applicants.forEach((user) => {
      const row = el("tr");
      const name = el("td", "fw-semibold", [user.first_name, user.last_name].filter(Boolean).join(" "));
      if (!user.is_active) name.append(" ", el("span", "badge bg-secondary", "Inactive"));
      const when = el("td", "small text-muted", Api.timeAgo(user.date_joined));
      when.title = new Date(user.date_joined).toLocaleString();
      const bpo = el("td");
      bpo.append(yesNo(user.has_bpo_experience));
      const start = el("td");
      start.append(yesNo(user.can_start_soon));
      row.append(name, el("td", "small", user.email), el("td", "small", user.contact_number || "—"), bpo, start, when);
      body.append(row);
    });
  }

  function renderActivity(events) {
    const feed = document.getElementById("activityFeed");
    feed.replaceChildren();
    if (!events.length) {
      feed.append(el("p", "text-muted small mb-0", "No activity yet."));
      return;
    }
    events.forEach((event) => {
      const item = el("div", "activity-item d-flex");
      const label = el("div", "activite-label", Api.timeAgo(event.at));
      label.title = new Date(event.at).toLocaleString();
      const badge = el("i", `bi bi-circle-fill activity-badge ${ACTIVITY_COLORS[event.type] || "text-muted"} align-self-start`);
      item.append(label, badge, el("div", "activity-content", event.message));
      feed.append(item);
    });
  }

  function renderScreening(stats) {
    const box = document.getElementById("screeningSummary");
    box.replaceChildren();
    const total = stats.total || 0;
    [
      ["Has BPO experience", stats.bpo_experience, "bg-primary"],
      ["Has ESL experience", stats.esl_experience, "bg-info"],
      ["Can start very soon", stats.can_start_soon, "bg-success"],
    ].forEach(([label, count, color]) => {
      const percent = total ? Math.round((count / total) * 100) : 0;
      const row = el("div", "mb-3");
      const head = el("div", "d-flex justify-content-between small mb-1");
      head.append(el("span", "", label), el("span", "fw-semibold", `${count} of ${total} (${percent}%)`));
      const bar = el("div", "progress");
      bar.style.height = "8px";
      const fill = el("div", `progress-bar ${color}`);
      fill.style.width = `${percent}%`;
      fill.setAttribute("role", "progressbar");
      fill.setAttribute("aria-valuenow", String(percent));
      fill.setAttribute("aria-valuemin", "0");
      fill.setAttribute("aria-valuemax", "100");
      bar.append(fill);
      row.append(head, bar);
      box.append(row);
    });
  }

  let funnelChart = null;

  function renderOnboarding(info) {
    if (!info) return;
    document.querySelectorAll("[data-onboarding]").forEach((node) => {
      node.textContent = info[node.dataset.onboarding] ?? "–";
    });

    const target = document.getElementById("onboardingFunnel");
    const categories = info.funnel.map((step) => step.name);
    const values = info.funnel.map((step) => step.reached);
    if (typeof ApexCharts === "undefined") {
      target.textContent = "Chart library not loaded.";
    } else if (funnelChart) {
      funnelChart.updateOptions({ xaxis: { categories } });
      funnelChart.updateSeries([{ name: "Applicants", data: values }]);
    } else {
      funnelChart = new ApexCharts(target, {
        series: [{ name: "Applicants", data: values }],
        chart: { type: "bar", height: 320, toolbar: { show: false } },
        plotOptions: { bar: { horizontal: true, borderRadius: 3, barHeight: "65%", distributed: false } },
        colors: ["#2eca6a"],
        dataLabels: { enabled: true },
        xaxis: { categories, labels: { formatter: (value) => Math.round(value) } },
        tooltip: { y: { formatter: (value) => `${value} applicant${value === 1 ? "" : "s"}` } },
      });
      funnelChart.render();
    }

    const list = document.getElementById("stuckList");
    list.replaceChildren();
    if (!info.stuck.length) {
      list.append(el("li", "text-muted", "Nobody is stuck. 🎉"));
    }
    info.stuck.forEach((row) => {
      const item = el("li", "d-flex justify-content-between align-items-start gap-2 py-1 border-bottom");
      const left = el("div");
      const link = el("a", "fw-semibold", row.name);
      link.href = `/applicants/${row.id}/progress/`;
      left.append(link, el("div", "text-muted", row.step));
      item.append(left, el("span", "badge bg-warning text-dark", `${row.days} days`));
      list.append(item);
    });
    const viewAll = document.getElementById("stuckViewAll");
    viewAll.textContent = `View all (${info.stuck_count})`;
    viewAll.classList.toggle("d-none", info.stuck_count === 0);
  }

  async function load() {
    const { ok, status, data } = await Api.request("/dashboard/", { auth: true });
    if (status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/dashboard/");
      return;
    }
    const errorBox = document.getElementById("dashboardError");
    if (!ok) {
      Api.showAlert(errorBox, "danger", data.detail || `Could not load the dashboard (HTTP ${status}).`);
      return;
    }
    Api.hideAlert(errorBox);
    renderStats(data.applicants);
    renderChart(data.registrations_by_day);
    renderRecentApplicants(data.recent_applicants);
    renderActivity(data.recent_activity);
    renderScreening(data.applicants);
    renderOnboarding(data.onboarding);
  }

  // ------------------------------------------------------------ heads-up banner

  const headsUp = document.getElementById("headsUp");
  const headsUpText = document.getElementById("headsUpText");
  const headsUpRegistrationLinks = document.getElementById("headsUpRegistrationLinks");
  let headsUpDismissed = false;

  function renderHeadsUp(unread, pendingRequests) {
    if (headsUpDismissed) return;
    headsUpText.replaceChildren();
    if (unread) {
      headsUpText.append(`${unread} new applicant${unread === 1 ? " has" : "s have"} registered since you last checked. `);
    }
    if (pendingRequests) {
      const link = document.createElement("a");
      link.href = "/password-requests/";
      link.className = "alert-link";
      link.textContent = `${pendingRequests} password request${pendingRequests === 1 ? " is" : "s are"} waiting for review.`;
      headsUpText.append(link);
    }
    // "View" and "Mark as read" are about registrations only.
    headsUpRegistrationLinks.classList.toggle("d-none", !unread);
    headsUp.classList.toggle("d-none", !unread && !pendingRequests);
  }

  let lastUnread = null;
  document.addEventListener("cleveroaks:notifications", (event) => {
    const { unread, passwordRequests } = event.detail;
    renderHeadsUp(unread, passwordRequests ? passwordRequests.pending : 0);
    // New registrations arrived while the page is open: refresh the numbers.
    if (lastUnread !== null && unread > lastUnread) load();
    lastUnread = unread;
  });
  headsUp.addEventListener("closed.bs.alert", () => (headsUpDismissed = true));
  document.getElementById("headsUpMarkRead").addEventListener("click", (event) => {
    event.preventDefault();
    if (window.Notifications) window.Notifications.markAllRead();
  });

  // ------------------------------------------------------------ start

  // Confirm the session and role with the server, then load the dashboard.
  Api.request("/auth/me/", { auth: true }).then(({ ok, status, data }) => {
    if (status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/dashboard/");
      return;
    }
    if (!ok) return;
    const { role } = data;
    Api.session.save({ user: Layout.sessionUser(data) });
    if (role === "applicant") {
      window.location.replace(Api.homeFor(role));
      return;
    }
    Layout.renderUser(data);
    load();
  });

  // Keep "x min ago" labels fresh.
  setInterval(load, 5 * 60 * 1000);

  window.Dashboard = { reload: load };
})();
