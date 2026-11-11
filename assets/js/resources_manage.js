/**
 * Manage Resources (/resources/manage/): HR, IT and admins manage the
 * categories (shown in everyone's sidebar) and their items: text, video link
 * or upload, attachment, audience, published, order.
 */
(function () {
  "use strict";

  const session = Api.session.get();
  if (!session || !session.access) return; // layout.js is redirecting to login
  const role = session.user && session.user.role;
  if (!["hr", "it_specialist", "admin"].includes(role)) {
    window.location.replace(Api.homeFor(role));
    return;
  }
  const { el, body, video, attachment } = ResourceFormat;

  const alertBox = document.getElementById("manageAlert");
  const filter = document.getElementById("itemCategoryFilter");
  const search = document.getElementById("itemSearch");
  let categories = [];
  let items = [];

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
      Api.goToLogin("expired", "/resources/manage/");
      return true;
    }
    if (result.status === 403) {
      window.location.replace(Api.homeFor(role));
      return true;
    }
    return false;
  }

  // ------------------------------------------------------------ categories

  const LAYOUTS = [["articles", "Articles"], ["faq", "FAQ"], ["videos", "Videos"]];

  function renderCategories() {
    const list = document.getElementById("categoryList");
    list.replaceChildren(...categories.map((c) => {
      const item = el("div", `list-group-item${c.is_active ? "" : " bg-light"}`);
      const top = el("div", "d-flex align-items-center gap-2");
      const preview = el("span", "fs-5 text-primary");
      preview.append(icon(c.icon));
      const name = el("input", "form-control form-control-sm");
      name.value = c.name;
      name.maxLength = 60;
      name.setAttribute("aria-label", `Name of ${c.name}`);
      const count = el("span", "badge bg-light text-dark border text-nowrap", `${c.items} item${c.items === 1 ? "" : "s"}`);
      top.append(preview, name, count);

      const details = el("div", "row g-2 mt-1");
      const iconInput = el("input", "form-control form-control-sm");
      iconInput.value = c.icon;
      iconInput.maxLength = 40;
      iconInput.title = "A Bootstrap icon name, e.g. bi-book, bi-shield-check, bi-play-btn";
      iconInput.setAttribute("aria-label", `Icon of ${c.name}`);
      iconInput.addEventListener("input", () => {
        preview.replaceChildren(icon(/^bi-[a-z0-9-]+$/.test(iconInput.value.trim()) ? iconInput.value.trim() : "bi-question-square"));
      });
      const layout = el("select", "form-select form-select-sm");
      layout.setAttribute("aria-label", `Layout of ${c.name}`);
      LAYOUTS.forEach(([v, label]) => layout.append(new Option(label, v)));
      layout.value = c.layout;
      const order = el("input", "form-control form-control-sm");
      order.type = "number";
      order.min = "0";
      order.value = c.display_order;
      order.setAttribute("aria-label", `Order of ${c.name}`);
      const description = el("input", "form-control form-control-sm");
      description.value = c.description;
      description.maxLength = 200;
      description.placeholder = "Short description (shown on the page)";
      description.setAttribute("aria-label", `Description of ${c.name}`);
      const col = (node, cls) => {
        const d = el("div", cls);
        d.append(node);
        return d;
      };
      details.append(col(iconInput, "col-5"), col(layout, "col-4"), col(order, "col-3"), col(description, "col-12"));

      const actions = el("div", "d-flex align-items-center gap-2 mt-2");
      const switchWrap = el("div", "form-check form-switch mb-0 me-auto");
      const active = el("input", "form-check-input");
      active.type = "checkbox";
      active.setAttribute("role", "switch");
      active.checked = c.is_active;
      active.id = `cat-active-${c.id}`;
      const activeLabel = el("label", "form-check-label small", "In sidebar");
      activeLabel.htmlFor = active.id;
      switchWrap.append(active, activeLabel);
      const save = el("button", "btn btn-outline-primary btn-sm", "Save");
      save.type = "button";
      const remove = el("button", "btn btn-outline-danger btn-sm");
      remove.type = "button";
      remove.setAttribute("aria-label", `Delete ${c.name}`);
      remove.append(icon("bi-trash"));
      const error = el("div", "small text-danger mt-1");
      save.addEventListener("click", async () => {
        error.textContent = "";
        const restore = Api.busy(save, "");
        const result = await Api.request(`/resources/categories/${c.id}/`, {
          method: "PATCH", auth: true,
          body: { name: name.value.trim(), icon: iconInput.value.trim(), layout: layout.value,
                  display_order: Number(order.value) || 0, description: description.value.trim(), is_active: active.checked },
        });
        restore();
        if (leaving(result)) return;
        if (!result.ok) return void (error.textContent = messages(result.data, result.status));
        Api.showAlert(alertBox, "success", `Saved category "${result.data.name}". The sidebar updates on the next page load.`);
        await loadCategories();
        loadItems();
      });
      remove.addEventListener("click", async () => {
        if (!window.confirm(`Delete the category "${c.name}"?`)) return;
        const result = await Api.request(`/resources/categories/${c.id}/`, { method: "DELETE", auth: true });
        if (leaving(result)) return;
        if (!result.ok) return void (error.textContent = messages(result.data, result.status));
        Api.showAlert(alertBox, "success", `Deleted "${c.name}".`);
        await loadCategories();
        loadItems();
      });
      actions.append(switchWrap, save, remove);
      item.append(top, details, actions, error);
      return item;
    }));

    const keep = filter.value;
    filter.replaceChildren(new Option("All categories", ""));
    categories.forEach((c) => filter.append(new Option(c.name, String(c.id))));
    filter.value = keep;
  }

  async function loadCategories() {
    const result = await Api.request("/resources/categories/?manage=1", { auth: true });
    if (leaving(result)) return;
    categories = result.ok ? result.data : [];
    renderCategories();
  }

  const addCategoryForm = document.getElementById("addCategoryForm");
  Api.clearErrorsOnEdit(addCategoryForm);
  addCategoryForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.clearFieldErrors(addCategoryForm);
    const name = addCategoryForm.elements.name.value.trim();
    if (!name) return Api.showFieldErrors(addCategoryForm, { name: ["Enter the category name."] });
    const layout = addCategoryForm.elements.layout.value;
    const icons = { articles: "bi-journal-text", faq: "bi-question-circle", videos: "bi-play-btn" };
    const restore = Api.busy(document.getElementById("addCategorySubmit"), "");
    const result = await Api.request("/resources/categories/", {
      method: "POST", auth: true, body: { name, layout, icon: icons[layout], display_order: categories.length },
    });
    restore();
    if (leaving(result)) return;
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(addCategoryForm, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(alertBox, "danger", unmatched.join(" "));
      return;
    }
    addCategoryForm.reset();
    Api.showAlert(alertBox, "success", `Added "${result.data.name}". Add an item to it so it shows in the sidebar.`);
    loadCategories();
  });

  // ------------------------------------------------------------ items

  function renderItems() {
    const query = search.value.trim().toLowerCase();
    const rows = items.filter((i) => !query || `${i.title} ${i.body}`.toLowerCase().includes(query));
    document.getElementById("itemsCount").textContent = `| ${rows.length} shown`;
    const tbody = document.getElementById("itemsBody");
    if (!rows.length) {
      const tr = el("tr");
      const td = el("td", "text-center text-muted small py-4", "No items here yet. Click Add item.");
      td.colSpan = 5;
      tr.append(td);
      tbody.replaceChildren(tr);
      return;
    }
    tbody.replaceChildren(...rows.map((item) => {
      const tr = el("tr");
      const title = el("td");
      title.append(el("div", "fw-semibold", item.title));
      const extras = [];
      if (item.embed_url || item.video_file_url || item.video_url) extras.push("video");
      if (item.attachment_url) extras.push("attachment");
      title.append(el("div", "small text-muted", [`Updated ${new Date(item.updated_at).toLocaleDateString()}`,
        item.updated_by ? `by ${item.updated_by}` : "", extras.length ? `· ${extras.join(", ")}` : ""].filter(Boolean).join(" ")));
      const status = el("td");
      status.append(el("span", `badge ${item.is_published ? "bg-success" : "bg-secondary"}`, item.is_published ? "Published" : "Draft"));
      const actions = el("td", "text-end text-nowrap");
      const edit = el("button", "btn btn-outline-primary btn-sm me-1");
      edit.type = "button";
      edit.setAttribute("aria-label", `Edit ${item.title}`);
      edit.append(icon("bi-pencil"));
      edit.addEventListener("click", () => openItem(item));
      const remove = el("button", "btn btn-outline-danger btn-sm");
      remove.type = "button";
      remove.setAttribute("aria-label", `Delete ${item.title}`);
      remove.append(icon("bi-trash"));
      remove.addEventListener("click", async () => {
        if (!window.confirm(`Delete "${item.title}"?`)) return;
        const result = await Api.request(`/resources/items/${item.id}/`, { method: "DELETE", auth: true });
        if (leaving(result)) return;
        if (!result.ok) return Api.showAlert(alertBox, "danger", messages(result.data, result.status));
        Api.showAlert(alertBox, "success", `Deleted "${item.title}".`);
        loadItems();
        loadCategories();
      });
      actions.append(edit, remove);
      tr.append(title, el("td", "small", item.category.name), el("td", "small", item.audience_label), status, actions);
      return tr;
    }));
  }

  async function loadItems() {
    const q = new URLSearchParams({ manage: "1" });
    if (filter.value) q.set("category", filter.value);
    const result = await Api.request(`/resources/items/?${q}`, { auth: true });
    if (leaving(result)) return;
    items = result.ok ? result.data : [];
    renderItems();
    const chosen = categories.find((c) => String(c.id) === filter.value);
    document.getElementById("viewAsReader").href = chosen ? `/resources/?category=${chosen.slug}` : "/resources/";
  }

  filter.addEventListener("change", loadItems);
  search.addEventListener("input", renderItems);

  // ------------------------------------------------------------ add / edit modal

  const modalEl = document.getElementById("itemModal");
  const form = document.getElementById("itemForm");
  const formAlert = document.getElementById("itemAlert");
  let editing = null;

  function updateLabels() {
    const c = categories.find((x) => String(x.id) === form.elements.category.value);
    const isFaq = c && c.layout === "faq";
    document.getElementById("itemTitleLabel").textContent = isFaq ? "Question" : "Title";
    document.getElementById("itemBodyLabel").textContent = isFaq ? "Answer" : "Text";
  }

  function updatePreview() {
    const f = form.elements;
    const box = document.getElementById("itemPreview");
    const draft = {
      title: f.title.value.trim() || "(title)",
      body: f.body.value,
      video_url: f.video_url.value.trim(),
      embed_url: null,
      video_file_url: editing && editing.video_file_url && !f.remove_video_file.checked ? editing.video_file_url : null,
      attachment_url: editing && editing.attachment_url && !f.remove_attachment.checked ? editing.attachment_url : null,
      attachment_name: editing ? editing.attachment_name : "",
    };
    if (editing && draft.video_url === editing.video_url) draft.embed_url = editing.embed_url;
    const parts = [el("h6", "resource-title", draft.title)];
    const media = video(draft);
    if (media) parts.push(media);
    parts.push(body(draft.body));
    const file = attachment(draft);
    if (file) parts.push(file);
    if (f.video_file.files[0]) parts.push(el("div", "small text-muted mt-2", `New video: ${f.video_file.files[0].name}`));
    if (f.attachment.files[0]) parts.push(el("div", "small text-muted", `New attachment: ${f.attachment.files[0].name}`));
    if (draft.video_url && !draft.embed_url) {
      parts.push(el("div", "small text-muted mt-1", "YouTube/Vimeo links show as a player after saving."));
    }
    box.replaceChildren(...parts);
  }

  function openItem(item) {
    editing = item;
    form.reset();
    Api.hideAlert(formAlert);
    Api.clearFieldErrors(form);
    document.getElementById("itemTitle").textContent = item ? `Edit: ${item.title}` : "Add item";
    const f = form.elements;
    f.category.replaceChildren(new Option("Choose a category...", ""));
    categories.forEach((c) => f.category.append(new Option(c.name + (c.is_active ? "" : " (off)"), String(c.id))));
    f.category.value = item ? String(item.category.id) : filter.value || "";
    f.audience.value = item ? item.audience : "everyone";
    f.title.value = item ? item.title : "";
    f.body.value = item ? item.body : "";
    f.video_url.value = item ? item.video_url : "";
    f.display_order.value = item ? item.display_order : "0";
    f.is_published.checked = item ? item.is_published : true;
    document.getElementById("removeVideoWrap").classList.toggle("d-none", !(item && item.video_file_url));
    document.getElementById("removeAttachmentWrap").classList.toggle("d-none", !(item && item.attachment_url));
    updateLabels();
    updatePreview();
    bootstrap.Modal.getOrCreateInstance(modalEl).show();
  }

  document.getElementById("addItemButton").addEventListener("click", () => openItem(null));
  form.elements.category.addEventListener("change", updateLabels);
  form.addEventListener("input", updatePreview);
  form.addEventListener("change", updatePreview);
  Api.clearErrorsOnEdit(form);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(formAlert);
    Api.clearFieldErrors(form);
    const f = form.elements;
    const errors = {};
    if (!f.category.value) errors.category = ["Choose the category."];
    if (!f.title.value.trim()) errors.title = ["Enter the title."];
    const videoFile = f.video_file.files[0];
    if (videoFile && videoFile.size > 300 * 1024 * 1024) errors.video_file = ["The video must be 300 MB or smaller."];
    const file = f.attachment.files[0];
    if (file && file.size > 10 * 1024 * 1024) errors.attachment = ["The file must be 10 MB or smaller."];
    if (Object.keys(errors).length) return Api.showFieldErrors(form, errors);

    const data = new FormData();
    data.append("category", f.category.value);
    data.append("title", f.title.value.trim());
    data.append("body", f.body.value);
    data.append("video_url", f.video_url.value.trim());
    data.append("audience", f.audience.value);
    data.append("display_order", f.display_order.value || "0");
    data.append("is_published", f.is_published.checked ? "true" : "false");
    if (videoFile) data.append("video_file", videoFile);
    else if (f.remove_video_file.checked) data.append("remove_video_file", "true");
    if (file) data.append("attachment", file);
    else if (f.remove_attachment.checked) data.append("remove_attachment", "true");

    const restore = Api.busy(document.getElementById("itemSubmit"), videoFile ? "Uploading..." : "Saving...");
    const result = await Api.request(editing ? `/resources/items/${editing.id}/` : "/resources/items/", {
      method: editing ? "PATCH" : "POST", auth: true, body: data,
    });
    restore();
    if (leaving(result)) return;
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(form, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(formAlert, "danger", unmatched.join(" "));
      return;
    }
    bootstrap.Modal.getOrCreateInstance(modalEl).hide();
    Api.showAlert(alertBox, "success", `Saved "${result.data.title}" in ${result.data.category.name}` +
      (result.data.is_published ? "." : " as a draft."));
    loadItems();
    loadCategories();
  });

  (async () => {
    await loadCategories();
    loadItems();
  })();
})();
