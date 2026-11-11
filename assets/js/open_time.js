/**
 * 51Talk Open Time (/open-time/). Admins and IT specialists upload; HR only views.
 * Upload a lesson date's Teacher
 * Open Time table (CSV from a scraping extension, or pasted) and view it:
 * teachers x half-hour slots, colored Opened / Booked / Closed, with search,
 * date switching and "jump to" 00/06/12/18.
 */
(function () {
  "use strict";

  const session = Api.session.get();
  if (!session || !session.access) return; // layout.js is redirecting to login
  const role = session.user && session.user.role;
  if (role !== "admin" && role !== "it_specialist" && role !== "hr") {
    window.location.replace(Api.homeFor(role));
    return;
  }
  // HR monitors only: no uploading and no deleting (the API refuses them too).
  // The upload card is shown only to IT and admins (data-roles, layout.js).
  const canManage = role !== "hr";

  const LABELS = { opened: "Opened", booked: "Booked", closed: "Closed", other: "Other" };
  const alertBox = document.getElementById("openTimeAlert");
  const form = document.getElementById("importForm");
  const viewDate = document.getElementById("viewDate");
  const search = document.getElementById("teacherSearch");
  const scroller = document.getElementById("openTimeScroll");
  const unmatchedOnly = document.getElementById("unmatchedOnly");
  let data = null;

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
      Api.goToLogin("expired", "/open-time/");
      return true;
    }
    if (result.status === 403) {
      window.location.replace(Api.homeFor(role));
      return true;
    }
    return false;
  }

  function niceDate(value) {
    return new Date(`${value}T00:00:00`).toLocaleDateString(undefined, { weekday: "short", year: "numeric", month: "short", day: "numeric" });
  }

  // ------------------------------------------------------------ table

  function render() {
    const head = document.getElementById("openTimeHead");
    const body = document.getElementById("openTimeBody");
    const t = data.totals;
    document.getElementById("openTimeSummary").textContent =
      `| ${data.teachers.length} teacher${data.teachers.length === 1 ? "" : "s"} · ${t.opened} opened · ${t.booked} booked · ${t.closed} closed` +
      (data.unmatched ? ` · ${data.unmatched} not found in Cleveroaks` : "");
    const info = document.getElementById("importInfo");
    info.replaceChildren();
    if (data.last_import) {
      const i = data.last_import;
      info.append(`Imported ${new Date(i.created_at).toLocaleString()}${i.uploaded_by ? ` by ${i.uploaded_by}` : ""} from "${i.file_name}". `);
      i.warnings.forEach((w) => info.append(el("span", "text-warning-emphasis", w + " ")));
    }
    if (data.last_import && canManage) {
      const i = data.last_import;
      const remove = el("button", "btn btn-link btn-sm p-0 text-danger", "Delete this date's data");
      remove.type = "button";
      remove.addEventListener("click", async () => {
        if (!window.confirm(`Delete the open time for ${niceDate(data.date)}?`)) return;
        const result = await Api.request(`/opentime/imports/${i.id}/`, { method: "DELETE", auth: true });
        if (leaving(result)) return;
        Api.showAlert(alertBox, result.ok ? "success" : "danger", result.ok ? "Deleted." : messages(result.data, result.status));
        load();
      });
      info.append(remove);
    }

    const headRow = el("tr");
    headRow.append(el("th", "sticky-col", "Teacher name"));
    data.times.forEach((time) => {
      const th = el("th", "text-center", time);
      th.dataset.time = time;
      headRow.append(th);
    });
    ["Opened", "Booked", "Closed"].forEach((label) => headRow.append(el("th", "text-center count-col", label)));
    head.replaceChildren(headRow);

    if (!data.teachers.length) {
      const row = el("tr");
      const td = el("td", "text-center text-muted small py-4",
        data.last_import ? "No teachers match the filters."
          : canManage ? "No data for this date yet. Upload the table above."
            : "No data for this date yet. IT or an admin uploads it.");
      td.colSpan = data.times.length + 4;
      row.append(td);
      body.replaceChildren(row);
      return;
    }
    body.replaceChildren(...data.teachers.map((teacher) => {
      const row = el("tr");
      const nameCell = el("th", "sticky-col fw-normal", teacher.name);
      if (teacher.registered) {
        nameCell.title = `Registered: ${teacher.registered.name}`;
        nameCell.append(el("div", "small text-success", `✓ ${teacher.registered.name}`));
      } else {
        nameCell.append(el("div", "badge text-bg-danger fw-normal d-block mt-1", "No teacher name found"));
      }
      row.append(nameCell);
      data.times.forEach((time) => {
        const cell = teacher.slots[time];
        const td = el("td", "text-center p-1");
        if (cell) {
          const label = cell.status === "other" ? cell.raw : LABELS[cell.status];
          td.append(el("span", `slot slot-${cell.status}`, label));
        }
        row.append(td);
      });
      ["opened", "booked", "closed"].forEach((s) => row.append(el("td", "text-center count-col", String(teacher.counts[s]))));
      return row;
    }));
  }

  async function load(day) {
    const q = new URLSearchParams();
    if (day || viewDate.value) q.set("date", day || viewDate.value);
    if (search.value.trim()) q.set("search", search.value.trim());
    if (unmatchedOnly.checked) q.set("unmatched", "1");
    const result = await Api.request(`/opentime/schedule/?${q}`, { auth: true });
    if (leaving(result)) return;
    if (!result.ok) {
      Api.showAlert(alertBox, "danger", messages(result.data, result.status));
      return;
    }
    data = result.data;
    const dates = data.dates.map(String);
    if (!dates.includes(String(data.date))) dates.unshift(String(data.date));
    viewDate.replaceChildren(...dates.map((d) => new Option(niceDate(d), d)));
    viewDate.value = String(data.date);
    render();
  }

  viewDate.addEventListener("change", () => load(viewDate.value));
  document.getElementById("prevDate").addEventListener("click", () => {
    if (viewDate.selectedIndex < viewDate.options.length - 1) load(viewDate.options[viewDate.selectedIndex + 1].value);
  });
  document.getElementById("nextDate").addEventListener("click", () => {
    if (viewDate.selectedIndex > 0) load(viewDate.options[viewDate.selectedIndex - 1].value);
  });
  unmatchedOnly.addEventListener("change", () => load());
  let timer = null;
  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => load(), 300);
  });
  document.querySelectorAll("[data-jump]").forEach((button) => button.addEventListener("click", () => {
    if (!data) return;
    const target = data.times.find((t) => t >= `${button.dataset.jump}:00`);
    const th = target && document.querySelector(`#openTimeHead th[data-time="${target}"]`);
    if (!th) return;
    // Put the chosen column right after the frozen "Teacher name" column.
    const sticky = document.querySelector("#openTimeHead .sticky-col");
    const stickyRight = sticky ? sticky.getBoundingClientRect().right : scroller.getBoundingClientRect().left;
    scroller.scrollTo({ left: scroller.scrollLeft + th.getBoundingClientRect().left - stickyRight, behavior: "smooth" });
  }));

  // ------------------------------------------------------------ console script (help)

  const scraperCode = document.getElementById("scraperCode");
  fetch(scraperCode.dataset.src)
    .then((response) => (response.ok ? response.text() : Promise.reject(response.status)))
    .then((code) => { scraperCode.value = code; })
    .catch(() => { scraperCode.value = "Couldn't load the script. Refresh the page and try again."; });

  document.getElementById("copyScraper").addEventListener("click", async () => {
    const done = document.getElementById("copyScraperDone");
    let copied = false;
    try {
      // The clipboard API needs https or localhost; on the LAN address fall back to selecting + copy.
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(scraperCode.value);
        copied = true;
      }
    } catch (err) { /* fall back below */ }
    if (!copied) {
      scraperCode.focus();
      scraperCode.select();
      try { copied = document.execCommand("copy"); } catch (err) { copied = false; }
    }
    done.textContent = copied ? "Copied." : "Select the script below and press Ctrl+C.";
    done.classList.toggle("text-success", copied);
    done.classList.toggle("text-danger", !copied);
    done.classList.remove("d-none");
    setTimeout(() => done.classList.add("d-none"), 4000);
  });

  // ------------------------------------------------------------ import

  const pad = (n) => String(n).padStart(2, "0");
  const now = new Date();
  form.elements.lesson_date.value = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  Api.clearErrorsOnEdit(form);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(alertBox);
    Api.clearFieldErrors(form);
    const f = form.elements;
    const file = f.file.files[0];
    const text = f.text.value;
    const errors = {};
    if (!f.lesson_date.value) errors.lesson_date = ["Choose the lesson date the table is for."];
    if (!file && !text.trim()) errors.file = ["Choose a CSV file or paste the table."];
    if (file && file.size > 5 * 1024 * 1024) errors.file = ["The file must be 5 MB or smaller."];
    if (Object.keys(errors).length) return Api.showFieldErrors(form, errors);

    const body = new FormData();
    body.append("lesson_date", f.lesson_date.value);
    if (file) body.append("file", file);
    else body.append("text", text);
    const restore = Api.busy(document.getElementById("importSubmit"), "Uploading...");
    const result = await Api.request("/opentime/imports/", { method: "POST", auth: true, body });
    restore();
    if (leaving(result)) return;
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(form, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(alertBox, "danger", unmatched.join(" "));
      return;
    }
    const r = result.data;
    Api.showAlert(alertBox, r.warnings.length ? "warning" : "success",
      `Imported ${r.teachers} teachers (${r.slots} time slots) for ${niceDate(r.lesson_date)}` +
      `${r.replaced_previous ? ", replacing the earlier upload" : ""}. ${r.warnings.join(" ")}`);
    f.file.value = "";
    f.text.value = "";
    load(r.lesson_date);
  });

  load();
})();
