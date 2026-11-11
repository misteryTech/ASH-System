/**
 * Announcements management (/announcements/): list, filter, add/edit with
 * image preview, active toggle, reorder, delete and banner preview.
 * HR, IT specialists and admins; the API enforces it (403 for applicants).
 */
(function () {
  "use strict";

  const STAFF_ROLES = ["hr", "it_specialist", "admin"];
  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  const role = current.user && current.user.role;
  if (!STAFF_ROLES.includes(role)) {
    window.location.replace(Api.homeFor(role));
    return;
  }

  const STATUS_BADGES = {
    live: "bg-success",
    scheduled: "bg-info text-dark",
    expired: "bg-secondary",
    inactive: "bg-light text-dark border",
  };
  const RECOMMENDED = { width: 1600, height: 500 };
  const RATIO_TOLERANCE = 0.25; // same as the server (announcements/images.py)
  const MAX_BYTES = 5 * 1024 * 1024;
  const TYPES = ["image/jpeg", "image/png", "image/webp"];

  const alertBox = document.getElementById("announcementsAlert");
  const body = document.getElementById("announcementsBody");
  const filters = document.getElementById("announcementFilters");
  let rows = [];

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function formatDateTime(value) {
    return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  }

  /** ISO -> value for <input type="datetime-local"> in local time. */
  function toLocalInput(value) {
    if (!value) return "";
    const d = new Date(value);
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function filtered() {
    return Boolean(filters.elements.search.value.trim() || filters.elements.status.value);
  }

  function sessionExpired() {
    Api.session.clear();
    Api.goToLogin("expired", "/announcements/");
  }

  function messages(data, status) {
    return Object.values(data || {}).flat().join(" ") || `HTTP ${status}`;
  }

  // ------------------------------------------------------------ list

  function messageRow(text) {
    const row = el("tr");
    const cell = el("td", "text-center text-muted small py-4", text);
    cell.colSpan = 8;
    row.append(cell);
    return row;
  }

  function render() {
    body.replaceChildren();
    document.getElementById("announcementsCount").textContent = `| ${rows.length} shown`;
    const reorderable = !filtered();
    document.getElementById("reorderNote").classList.toggle("d-none", reorderable || rows.length < 2);
    if (!rows.length) {
      body.append(messageRow(filtered() ? "No announcements match these filters." : "No announcements yet. Add one to show a banner to applicants."));
      return;
    }

    rows.forEach((item, index) => {
      const row = el("tr");

      const order = el("td");
      const group = el("div", "btn-group-vertical btn-group-sm");
      [["up", -1, "bi-chevron-up"], ["down", 1, "bi-chevron-down"]].forEach(([label, delta, icon]) => {
        const button = el("button", "btn btn-outline-secondary py-0");
        button.type = "button";
        button.title = `Move ${label}`;
        button.setAttribute("aria-label", `Move “${item.title}” ${label}`);
        button.disabled = !reorderable || index + delta < 0 || index + delta >= rows.length;
        button.append(el("i", `bi ${icon}`));
        button.addEventListener("click", () => move(index, delta));
        group.append(button);
      });
      order.append(group);

      const imageCell = el("td");
      const thumb = el("img", "announcement-thumb");
      thumb.src = item.image_url;
      thumb.alt = item.alt_text;
      thumb.loading = "lazy";
      imageCell.append(thumb);

      const titleCell = el("td");
      titleCell.append(el("div", "fw-semibold", item.title));
      if (item.caption) titleCell.append(el("div", "small text-muted", item.caption));
      if (item.link_url) {
        const link = el("a", "small", "Learn more link");
        link.href = item.link_url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        titleCell.append(link);
      }

      const schedule = el("td", "small");
      schedule.append(el("div", "", `Starts ${formatDateTime(item.start_at)}`));
      schedule.append(el("div", "text-muted", item.end_at ? `Ends ${formatDateTime(item.end_at)}` : "No end date"));

      const statusCell = el("td");
      statusCell.append(el("span", `badge ${STATUS_BADGES[item.status] || "bg-secondary"}`, item.status_label));

      const activeCell = el("td", "text-center");
      const switchWrap = el("div", "form-check form-switch d-inline-block mb-0");
      const toggle = el("input", "form-check-input");
      toggle.type = "checkbox";
      toggle.setAttribute("role", "switch");
      toggle.checked = item.is_active;
      toggle.setAttribute("aria-label", `“${item.title}” active`);
      toggle.addEventListener("change", () => setActive(item, toggle));
      switchWrap.append(toggle);
      activeCell.append(switchWrap);

      const creator = el("td", "small");
      creator.append(el("div", "", item.created_by ? item.created_by.name : "—"));
      creator.append(el("div", "text-muted", Api.timeAgo(item.created_at)));

      const actions = el("td", "text-end text-nowrap");
      const edit = el("button", "btn btn-outline-primary btn-sm me-1", "Edit");
      edit.type = "button";
      edit.addEventListener("click", () => openForm(item));
      const remove = el("button", "btn btn-outline-danger btn-sm", "Delete");
      remove.type = "button";
      remove.addEventListener("click", () => confirmDelete(item));
      actions.append(edit, remove);

      row.append(order, imageCell, titleCell, schedule, statusCell, activeCell, creator, actions);
      body.append(row);
    });
  }

  let requestId = 0;

  async function load() {
    const query = new URLSearchParams();
    if (filters.elements.search.value.trim()) query.set("search", filters.elements.search.value.trim());
    if (filters.elements.status.value) query.set("status", filters.elements.status.value);
    const thisRequest = ++requestId;
    const { ok, status, data } = await Api.request(`/announcements/?${query}`, { auth: true });
    if (thisRequest !== requestId) return;
    if (status === 401) return sessionExpired();
    if (status === 403) {
      window.location.replace(Api.homeFor(role));
      return;
    }
    if (!ok) {
      body.replaceChildren(messageRow("Could not load announcements."));
      Api.showAlert(alertBox, "danger", messages(data, status));
      return;
    }
    rows = data;
    render();
  }

  let searchTimer = null;
  filters.addEventListener("submit", (event) => event.preventDefault());
  filters.elements.search.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(load, 300);
  });
  filters.elements.status.addEventListener("change", load);

  // ------------------------------------------------------------ active toggle & reorder

  async function setActive(item, toggle) {
    toggle.disabled = true;
    const { ok, status, data } = await Api.request(`/announcements/${item.id}/`, {
      method: "PATCH",
      auth: true,
      body: { is_active: toggle.checked },
    });
    toggle.disabled = false;
    if (status === 401) return sessionExpired();
    if (!ok) {
      toggle.checked = !toggle.checked;
      Api.showAlert(alertBox, "danger", messages(data, status));
      return;
    }
    Api.showAlert(alertBox, "success", `“${data.title}” is now ${data.is_active ? "active" : "inactive"} (${data.status_label}).`);
    load();
  }

  async function move(index, delta) {
    const ids = rows.map((r) => r.id);
    [ids[index], ids[index + delta]] = [ids[index + delta], ids[index]];
    body.querySelectorAll("button").forEach((b) => (b.disabled = true));
    const { ok, status, data } = await Api.request("/announcements/reorder/", { method: "POST", auth: true, body: { ids } });
    if (status === 401) return sessionExpired();
    if (!ok) {
      Api.showAlert(alertBox, "danger", messages(data, status));
      load();
      return;
    }
    rows = data;
    render();
  }

  // ------------------------------------------------------------ add / edit

  const formModalEl = document.getElementById("announcementModal");
  const form = document.getElementById("announcementForm");
  const formAlert = document.getElementById("formAlert");
  const preview = document.getElementById("imagePreview");
  const ratioWarning = document.getElementById("ratioWarning");
  const dimensions = document.getElementById("imageDimensions");
  let editing = null;
  let previewUrl = null;

  function showPreview(src) {
    preview.replaceChildren();
    preview.classList.toggle("is-empty", !src);
    if (src) {
      const img = el("img");
      img.src = src;
      img.alt = "";
      preview.append(img);
    } else {
      preview.append(el("span", "small", "No image chosen"));
    }
  }

  function checkRatio(width, height) {
    dimensions.textContent = width ? `This image: ${width}×${height}.` : "";
    const target = RECOMMENDED.width / RECOMMENDED.height;
    const off = width && height && Math.abs(width / height - target) / target > RATIO_TOLERANCE;
    ratioWarning.classList.toggle("d-none", !off);
    ratioWarning.textContent = off
      ? `This image is ${width}×${height}. The banner is a wide ${RECOMMENDED.width}×${RECOMMENDED.height} strip, so parts of it will be cropped. You can still save it.`
      : "";
  }

  function openForm(item) {
    editing = item || null;
    Api.hideAlert(formAlert);
    Api.clearFieldErrors(form);
    form.reset();
    ratioWarning.classList.add("d-none");
    dimensions.textContent = "";
    document.getElementById("announcementModalTitle").textContent = item ? "Edit announcement" : "Add announcement";
    document.getElementById("imageRequiredMark").classList.toggle("d-none", Boolean(item));
    const f = form.elements;
    f.title.value = item ? item.title : "";
    f.caption.value = item ? item.caption : "";
    f.alt_text.value = item ? item.alt_text : "";
    f.link_url.value = item ? item.link_url : "";
    f.start_at.value = item ? toLocalInput(item.start_at) : "";
    f.end_at.value = item ? toLocalInput(item.end_at) : "";
    f.is_active.checked = item ? item.is_active : true;
    document.getElementById("captionCount").textContent = String(f.caption.value.length);
    showPreview(item ? item.image_url : null);
    bootstrap.Modal.getOrCreateInstance(formModalEl).show();
  }

  form.elements.caption.addEventListener("input", () => {
    document.getElementById("captionCount").textContent = String(form.elements.caption.value.length);
  });

  form.elements.image.addEventListener("change", () => {
    Api.clearFieldErrors(form);
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
    const file = form.elements.image.files[0];
    if (!file) {
      showPreview(editing ? editing.image_url : null);
      checkRatio(0, 0);
      return;
    }
    if (!TYPES.includes(file.type)) {
      Api.showFieldErrors(form, { image: ["Upload a JPG, PNG or WEBP image."] });
      return;
    }
    if (file.size > MAX_BYTES) {
      Api.showFieldErrors(form, { image: ["The image must be 5 MB or smaller."] });
      return;
    }
    previewUrl = URL.createObjectURL(file);
    showPreview(previewUrl);
    const probe = new Image();
    probe.onload = () => checkRatio(probe.naturalWidth, probe.naturalHeight);
    probe.src = previewUrl;
  });

  Api.clearErrorsOnEdit(form);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(formAlert);
    Api.clearFieldErrors(form);
    const f = form.elements;
    const file = f.image.files[0];

    const errors = {};
    if (!f.title.value.trim()) errors.title = ["This field is required."];
    if (!f.alt_text.value.trim()) errors.alt_text = ["Describe the image for people using screen readers."];
    if (!editing && !file) errors.image = ["Choose a banner image."];
    if (file && !TYPES.includes(file.type)) errors.image = ["Upload a JPG, PNG or WEBP image."];
    if (file && file.size > MAX_BYTES) errors.image = ["The image must be 5 MB or smaller."];
    if (f.link_url.value.trim() && !/^https?:\/\//i.test(f.link_url.value.trim())) {
      errors.link_url = ["Enter a full http:// or https:// link."];
    }
    if (f.start_at.value && f.end_at.value && new Date(f.end_at.value) <= new Date(f.start_at.value)) {
      errors.end_at = ["The end must be after the start."];
    }
    if (Object.keys(errors).length) {
      Api.showFieldErrors(form, errors);
      return;
    }

    const data = new FormData();
    data.append("title", f.title.value.trim());
    data.append("caption", f.caption.value.trim());
    data.append("alt_text", f.alt_text.value.trim());
    data.append("link_url", f.link_url.value.trim());
    if (f.start_at.value) data.append("start_at", new Date(f.start_at.value).toISOString());
    data.append("end_at", f.end_at.value ? new Date(f.end_at.value).toISOString() : "");
    data.append("is_active", f.is_active.checked ? "true" : "false");
    if (file) data.append("image", file);

    const restore = Api.busy(document.getElementById("formSubmit"), "Saving...");
    const result = await Api.request(editing ? `/announcements/${editing.id}/` : "/announcements/", {
      method: editing ? "PATCH" : "POST",
      auth: true,
      body: data,
    });
    restore();
    if (result.status === 401) return sessionExpired();
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(form, result.data) : [messages(result.data, result.status)];
      Api.showAlert(formAlert, "danger", unmatched.length ? unmatched.join(" ") : "Please correct the highlighted fields.");
      return;
    }
    bootstrap.Modal.getOrCreateInstance(formModalEl).hide();
    const warnings = result.data.warnings || [];
    Api.showAlert(
      alertBox,
      warnings.length ? "warning" : "success",
      `${editing ? "Saved" : "Added"} “${result.data.title}” (${result.data.status_label}).` + (warnings.length ? ` ${warnings.join(" ")}` : "")
    );
    load();
  });

  formModalEl.addEventListener("hidden.bs.modal", () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
    editing = null;
  });

  document.getElementById("addButton").addEventListener("click", () => openForm(null));

  // ------------------------------------------------------------ delete

  const deleteModalEl = document.getElementById("deleteModal");
  let deleting = null;

  function confirmDelete(item) {
    deleting = item;
    document.getElementById("deleteName").textContent = item.title;
    bootstrap.Modal.getOrCreateInstance(deleteModalEl).show();
  }

  document.getElementById("deleteConfirm").addEventListener("click", async (event) => {
    if (!deleting) return;
    const restore = Api.busy(event.currentTarget, "Deleting...");
    const { ok, status, data } = await Api.request(`/announcements/${deleting.id}/`, { method: "DELETE", auth: true });
    restore();
    if (status === 401) return sessionExpired();
    bootstrap.Modal.getOrCreateInstance(deleteModalEl).hide();
    if (ok) Api.showAlert(alertBox, "success", `Deleted “${deleting.title}”.`);
    else Api.showAlert(alertBox, "danger", messages(data, status));
    deleting = null;
    load();
  });

  // ------------------------------------------------------------ preview

  const previewModalEl = document.getElementById("previewModal");
  document.getElementById("previewButton").addEventListener("click", async (event) => {
    const restore = Api.busy(event.currentTarget, "Loading...");
    const { ok, status, data } = await Api.request("/announcements/live/", { auth: true });
    restore();
    if (status === 401) return sessionExpired();
    if (!ok) {
      Api.showAlert(alertBox, "danger", messages(data, status));
      return;
    }
    const container = document.getElementById("previewBanner");
    AnnouncementBanner.render(container, data, { id: "previewCarousel" });
    document.getElementById("previewEmpty").classList.toggle("d-none", data.length > 0);
    bootstrap.Modal.getOrCreateInstance(previewModalEl).show();
  });
  // Stop the preview carousel cycling in the background once closed.
  previewModalEl.addEventListener("hidden.bs.modal", () => {
    AnnouncementBanner.render(document.getElementById("previewBanner"), []);
  });

  load();
})();
