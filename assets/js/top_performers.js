/**
 * Top Performers (/recognition/top-performers/): HR, IT and admins choose
 * hired teachers to feature in the Home page carousel (title, period, message,
 * optional portrait, order, on/off). /api/recognition/top-performers/.
 */
(function () {
  "use strict";

  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  const role = current.user && current.user.role;
  if (!["hr", "it_specialist", "admin"].includes(role)) {
    window.location.replace(Api.homeFor(role));
    return;
  }

  const alertBox = document.getElementById("performersAlert");
  const grid = document.getElementById("performersGrid");
  const modalEl = document.getElementById("performerModal");
  const form = document.getElementById("performerForm");
  const formAlert = document.getElementById("performerAlert");
  const preview = document.getElementById("performerPreview");
  let rows = [];
  let teachers = [];
  let editing = null;
  let previewUrl = null;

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

  function messages(data, status) {
    return Object.values(data || {}).flat().join(" ") || `HTTP ${status}`;
  }

  function leaving(result) {
    if (result.status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/recognition/top-performers/");
      return true;
    }
    if (result.status === 403) {
      window.location.replace(Api.homeFor(role));
      return true;
    }
    return false;
  }

  /** The portrait (image or initials) with the title ribbon, like the Home carousel. */
  function fillPortrait(box, imageUrl, initialsText, title) {
    box.replaceChildren();
    if (imageUrl) {
      const img = el("img");
      img.src = imageUrl;
      img.alt = "";
      box.append(img);
    } else {
      box.append(el("span", "top-performer-initials", initialsText || "?"));
    }
    const ribbon = el("div", "top-performer-ribbon");
    ribbon.append(icon("bi-trophy-fill me-1"), title || "Top Performer");
    box.append(ribbon);
  }

  // ------------------------------------------------------------ list

  function render() {
    document.getElementById("performersCount").textContent =
      `| ${rows.filter((r) => r.is_active).length} shown on Home, ${rows.length} total`;
    if (!rows.length) {
      grid.replaceChildren(el("div", "col-12 text-center text-muted small py-4", "No top performers selected yet."));
      return;
    }
    grid.replaceChildren(...rows.map((row) => {
      const col = el("div", "col-xxl-3 col-lg-4 col-md-6");
      const card = el("div", `top-performer-slide h-100 d-flex flex-column${row.is_active ? "" : " opacity-50"}`);
      const portrait = el("div", "top-performer-portrait");
      fillPortrait(portrait, row.image_url, row.teacher.initials, row.title);
      const caption = el("div", "top-performer-caption pb-2");
      caption.append(el("div", "top-performer-name", row.teacher.name));
      if (row.period) caption.append(el("div", "top-performer-period", row.period));
      if (row.message) caption.append(el("div", "top-performer-message", row.message));
      const badges = el("div", "d-flex flex-wrap justify-content-center gap-1 mt-2");
      badges.append(el("span", `badge ${row.is_active ? "bg-success" : "bg-secondary"}`, row.is_active ? "Shown on Home" : "Hidden"));
      badges.append(el("span", "badge bg-light text-dark border", `Order ${row.display_order}`));
      if (!row.teacher.hired) badges.append(el("span", "badge bg-warning text-dark", "No longer hired"));
      else if (row.teacher.employment_status_label && row.teacher.employment_status_label !== "Active" &&
               row.teacher.employment_status_label !== "On Leave") {
        badges.append(el("span", "badge bg-warning text-dark", `${row.teacher.employment_status_label}: not shown`));
      }
      caption.append(badges);

      const actions = el("div", "d-flex gap-2 justify-content-center px-3 pb-3 mt-auto");
      const edit = el("button", "btn btn-outline-primary btn-sm");
      edit.type = "button";
      edit.append(icon("bi-pencil"), " Edit");
      edit.addEventListener("click", () => openModal(row));
      const toggle = el("button", "btn btn-outline-secondary btn-sm");
      toggle.type = "button";
      toggle.append(icon(row.is_active ? "bi-eye-slash" : "bi-eye"), row.is_active ? " Hide" : " Show");
      toggle.addEventListener("click", () => patch(row, { is_active: !row.is_active }, toggle));
      const remove = el("button", "btn btn-outline-danger btn-sm");
      remove.type = "button";
      remove.setAttribute("aria-label", `Remove ${row.teacher.name}`);
      remove.append(icon("bi-trash"));
      remove.addEventListener("click", async () => {
        if (!window.confirm(`Remove ${row.teacher.name} as ${row.title}?`)) return;
        const restore = Api.busy(remove, "");
        const result = await Api.request(`/recognition/top-performers/${row.id}/`, { method: "DELETE", auth: true });
        restore();
        if (leaving(result)) return;
        if (!result.ok) return Api.showAlert(alertBox, "danger", messages(result.data, result.status));
        Api.showAlert(alertBox, "success", `Removed ${row.teacher.name}.`);
        load();
      });
      actions.append(edit, toggle, remove);
      card.append(portrait, caption, actions);
      col.append(card);
      return col;
    }));
  }

  async function patch(row, body, button) {
    const restore = Api.busy(button, "");
    const result = await Api.request(`/recognition/top-performers/${row.id}/`, { method: "PATCH", auth: true, body });
    restore();
    if (leaving(result)) return;
    if (!result.ok) return Api.showAlert(alertBox, "danger", messages(result.data, result.status));
    Api.showAlert(alertBox, "success", `${row.teacher.name} is ${result.data.is_active ? "shown on" : "hidden from"} the Home page.`);
    load();
  }

  async function load() {
    const result = await Api.request("/recognition/top-performers/", { auth: true });
    if (leaving(result)) return;
    if (!result.ok) {
      Api.showAlert(alertBox, "danger", `Could not load top performers. ${messages(result.data, result.status)}`);
      return;
    }
    rows = result.data;
    render();
  }

  // ------------------------------------------------------------ select / edit

  async function loadTeachers() {
    if (teachers.length) return;
    const result = await Api.request("/onboarding/applicants/?status=hired&page_size=100&ordering=first_name", { auth: true });
    if (leaving(result)) return;
    teachers = result.ok ? result.data.results : [];
  }

  function fillTeachers(selectedId) {
    const select = form.elements.teacher;
    const query = document.getElementById("performerTeacherSearch").value.trim().toLowerCase();
    select.replaceChildren(new Option(teachers.length ? "Choose a hired teacher..." : "No hired teachers yet", ""));
    teachers
      .filter((t) => !query || t.name.toLowerCase().includes(query) || String(t.id) === String(selectedId))
      .forEach((t) => {
        const label = t.onboarding.employment_status_label && t.onboarding.employment_status_label !== "Active"
          ? `${t.name} (${t.onboarding.employment_status_label})` : t.name;
        select.append(new Option(label, String(t.id)));
      });
    select.value = selectedId ? String(selectedId) : "";
  }

  function updatePreview() {
    const file = form.elements.portrait.files[0];
    const teacher = teachers.find((t) => String(t.id) === form.elements.teacher.value);
    const initialsText = teacher
      ? `${teacher.first_name[0] || ""}${teacher.last_name[0] || ""}`.toUpperCase()
      : editing ? editing.teacher.initials : "";
    let url = null;
    if (file) {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      previewUrl = URL.createObjectURL(file);
      url = previewUrl;
    } else if (editing && editing.has_portrait && !form.elements.remove_portrait.checked) {
      url = editing.image_url;
    } else if (teacher && teacher.profile_picture_url) {
      url = teacher.profile_picture_url;
    } else if (editing && !editing.has_portrait && editing.image_url && !teacher) {
      url = editing.image_url;
    }
    fillPortrait(preview, url, initialsText, form.elements.title.value.trim() || "Top Performer");
  }

  async function openModal(row) {
    editing = row;
    form.reset();
    Api.hideAlert(formAlert);
    Api.clearFieldErrors(form);
    document.getElementById("performerTitle").textContent = row ? `Edit: ${row.teacher.name}` : "Select top performer";
    await loadTeachers();
    document.getElementById("performerTeacherSearch").value = "";
    fillTeachers(row ? row.teacher.id : null);
    const f = form.elements;
    f.title.value = row ? row.title : "Top Performer";
    f.period.value = row ? row.period : new Date().toLocaleDateString(undefined, { month: "long", year: "numeric" });
    f.message.value = row ? row.message : "";
    f.display_order.value = row ? row.display_order : String(rows.length);
    f.is_active.checked = row ? row.is_active : true;
    document.getElementById("performerRemoveWrap").classList.toggle("d-none", !(row && row.has_portrait));
    document.getElementById("performerMessageCount").textContent = `${f.message.value.length} / 200`;
    updatePreview();
    bootstrap.Modal.getOrCreateInstance(modalEl).show();
  }

  document.getElementById("addPerformerButton").addEventListener("click", () => openModal(null));
  document.getElementById("performerTeacherSearch").addEventListener("input", () => {
    fillTeachers(form.elements.teacher.value);
    updatePreview();
  });
  ["teacher", "title", "portrait", "remove_portrait"].forEach((name) =>
    form.elements[name].addEventListener(name === "title" ? "input" : "change", updatePreview));
  form.elements.message.addEventListener("input", () => {
    document.getElementById("performerMessageCount").textContent = `${form.elements.message.value.length} / 200`;
  });
  Api.clearErrorsOnEdit(form);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(formAlert);
    Api.clearFieldErrors(form);
    const f = form.elements;
    if (!f.teacher.value) {
      Api.showFieldErrors(form, { teacher: ["Choose the teacher."] });
      return;
    }
    const file = f.portrait.files[0];
    if (file && file.size > 5 * 1024 * 1024) {
      Api.showFieldErrors(form, { portrait: ["The photo must be 5 MB or smaller."] });
      return;
    }
    const body = new FormData();
    body.append("teacher", f.teacher.value);
    body.append("title", f.title.value.trim());
    body.append("period", f.period.value.trim());
    body.append("message", f.message.value.trim());
    body.append("display_order", f.display_order.value || "0");
    body.append("is_active", f.is_active.checked ? "true" : "false");
    if (file) body.append("portrait", file);
    if (f.remove_portrait.checked && !file) body.append("remove_portrait", "true");

    const restore = Api.busy(document.getElementById("performerSubmit"), "Saving...");
    const result = await Api.request(editing ? `/recognition/top-performers/${editing.id}/` : "/recognition/top-performers/", {
      method: editing ? "PATCH" : "POST", auth: true, body,
    });
    restore();
    if (leaving(result)) return;
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(form, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(formAlert, "danger", unmatched.join(" "));
      return;
    }
    bootstrap.Modal.getOrCreateInstance(modalEl).hide();
    Api.showAlert(alertBox, "success", `${result.data.teacher.name} saved as ${result.data.title}` +
      (result.data.is_active ? " and shown on the Home page." : " (hidden)."));
    load();
  });

  modalEl.addEventListener("hidden.bs.modal", () => {
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
  });

  load();
})();
