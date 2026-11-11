/**
 * 51Talk Open Time Report (/open-time/report/), admins, IT specialists and HR (view only):
 * Opened / Booked / Closed totals per teacher and per day for a date range,
 * matched to Cleveroaks teaching profiles, plus the log of every upload.
 */
(function () {
  "use strict";

  const session = Api.session.get();
  if (!session || !session.access) return; // layout.js is redirecting to login
  const role = session.user && session.user.role;
  if (role !== "admin" && role !== "it_specialist" && role !== "hr") { // HR: view only
    window.location.replace(Api.homeFor(role));
    return;
  }

  const alertBox = document.getElementById("reportAlert");
  const form = document.getElementById("reportFilters");
  const f = form.elements;
  let rangeSet = false; // until the user picks dates, the server picks the last 30 days with data

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function messages(body, status) {
    return Object.values(body || {}).flat().join(" ") || `HTTP ${status}`;
  }

  function leaving(result) {
    if (result.status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/open-time/report/");
      return true;
    }
    if (result.status === 403) {
      window.location.replace(Api.homeFor(role));
      return true;
    }
    return false;
  }

  const niceDate = (value) =>
    new Date(`${value}T00:00:00`).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  const pct = (value) => (value === null || value === undefined ? "–" : `${value}%`);
  const num = (value) => Number(value).toLocaleString();

  function query(extra) {
    const q = new URLSearchParams(extra || {});
    if (rangeSet) {
      if (f.from.value) q.set("from", f.from.value);
      if (f.to.value) q.set("to", f.to.value);
      if (!f.from.value && !f.to.value) q.set("all", "1");
    }
    if (f.search.value.trim()) q.set("search", f.search.value.trim());
    if (f.unmatched.checked) q.set("unmatched", "1");
    return q;
  }

  function emptyRow(tbody, cols, text) {
    const row = el("tr");
    const td = el("td", "text-muted small text-center py-4", text);
    td.colSpan = cols;
    row.append(td);
    tbody.replaceChildren(row);
  }

  function numberCell(value) {
    return el("td", "text-end", num(value));
  }

  function render(data) {
    if (!rangeSet) {
      f.from.value = data.from || "";
      f.to.value = data.to || "";
    }
    document.getElementById("reportRange").textContent = data.from
      ? `Showing ${niceDate(data.from)} – ${niceDate(data.to)}.`
      : "Showing all dates.";

    const t = data.totals;
    const set = (key, text) => { document.querySelector(`[data-total="${key}"]`).textContent = text; };
    ["teachers", "days", "opened", "booked", "closed"].forEach((k) => set(k, num(t[k])));
    set("booked_rate", pct(t.booked_rate));
    set("unmatched", t.unmatched ? `${t.unmatched} not found in Cleveroaks` : "");

    const teacherRows = document.getElementById("teacherRows");
    if (!data.teachers.length) {
      emptyRow(teacherRows, 7, "No open time for these filters. Upload a CSV on the Open Time page.");
    } else {
      teacherRows.replaceChildren(...data.teachers.map((teacher) => {
        const row = el("tr");
        row.append(el("th", "fw-normal", teacher.name));
        const who = el("td");
        if (teacher.registered) who.append(el("span", "text-success", `✓ ${teacher.registered.name}`));
        else who.append(el("span", "badge text-bg-danger fw-normal", "No teacher name found"));
        row.append(who, numberCell(teacher.days), numberCell(teacher.opened), numberCell(teacher.booked),
          numberCell(teacher.closed), el("td", "text-end", pct(teacher.booked_rate)));
        return row;
      }));
    }

    const dayRows = document.getElementById("dayRows");
    if (!data.days.length) {
      emptyRow(dayRows, 6, "No days.");
    } else {
      dayRows.replaceChildren(...data.days.map((day) => {
        const row = el("tr");
        row.append(el("td", "", niceDate(day.date)), numberCell(day.teachers), numberCell(day.opened),
          numberCell(day.booked), numberCell(day.closed), el("td", "text-end", pct(day.booked_rate)));
        return row;
      }));
    }
  }

  function renderUploads(rows) {
    const tbody = document.getElementById("uploadRows");
    if (!rows.length) return emptyRow(tbody, 6, "No uploads in this range.");
    tbody.replaceChildren(...rows.map((u) => {
      const row = el("tr");
      const file = el("td", "text-break small", u.file_name);
      if (u.warnings.length) file.append(el("div", "text-warning-emphasis", u.warnings.join(" ")));
      const when = el("td", "small", new Date(u.created_at).toLocaleString());
      if (u.uploaded_by) when.append(el("div", "text-muted", u.uploaded_by));
      const state = el("td");
      state.append(u.is_current
        ? el("span", "badge text-bg-success", "Current")
        : el("span", "badge text-bg-secondary", "Replaced"));
      row.append(el("td", "text-nowrap", niceDate(u.lesson_date)), file, numberCell(u.teachers),
        el("td", "text-end text-nowrap", `${num(u.opened)} / ${num(u.booked)} / ${num(u.closed)}`), when, state);
      return row;
    }));
  }

  async function load() {
    Api.hideAlert(alertBox);
    const result = await Api.request(`/opentime/report/?${query()}`, { auth: true });
    if (leaving(result)) return;
    if (!result.ok) return Api.showAlert(alertBox, "danger", messages(result.data, result.status));
    render(result.data);

    const range = new URLSearchParams();
    if (result.data.from) range.set("from", result.data.from);
    if (result.data.to) range.set("to", result.data.to);
    const log = await Api.request(`/opentime/imports/?${range}`, { auth: true });
    if (leaving(log)) return;
    if (log.ok) renderUploads(log.data);
  }

  ["from", "to"].forEach((name) => f[name].addEventListener("change", () => {
    rangeSet = true;
    load();
  }));
  f.unmatched.addEventListener("change", load);
  let timer = null;
  f.search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(load, 300);
  });
  form.addEventListener("submit", (event) => event.preventDefault());
  document.getElementById("reportAll").addEventListener("click", () => {
    rangeSet = true;
    f.from.value = "";
    f.to.value = "";
    load();
  });
  document.getElementById("reportExport").addEventListener("click", async (event) => {
    const restore = Api.busy(event.currentTarget, "Preparing...");
    const result = await Api.download(`/opentime/report/?${query({ export: "csv" })}`, "open-time-report.csv");
    restore();
    if (!result.ok && !leaving(result)) Api.showAlert(alertBox, "danger", `Download failed (HTTP ${result.status}).`);
  });

  load();
})();
