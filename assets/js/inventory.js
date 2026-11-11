/**
 * Inventory (/inventory/): peripherals deployed at each center.
 * List with search / center / type / status filters and paging, add / edit /
 * delete, manage centers, manage types (staff can add their own), and QR
 * label printing.
 * IT specialists and admins only; anyone else (or a 403 from the API) is sent
 * to their home page.
 *
 * QR labels: each code holds ONLY the serial number (so labels keep working if
 * the server address changes), drawn as SVG with medium error correction and a
 * 4-module quiet zone, using the vendored qrcode-generator library.
 */
(function () {
  "use strict";

  const ALLOWED_ROLES = ["it_specialist", "admin"];
  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  const role = current.user && current.user.role;
  if (!ALLOWED_ROLES.includes(role)) {
    window.location.replace(Api.homeFor(role));
    return;
  }

  // Statuses are fixed (inventory/models.py); types come from the API (staff can add more).
  const CHOICES = {
    status: [
      ["working", "Working"], ["defective", "Defective"], ["under_repair", "Under Repair"],
      ["missing", "Missing"], ["retired", "Retired"],
    ],
  };
  const STATUS_BADGES = {
    working: "bg-success",
    defective: "bg-danger",
    under_repair: "bg-warning text-dark",
    missing: "bg-dark",
    retired: "bg-secondary",
  };
  const PAGE_SIZE = 20;

  const alertBox = document.getElementById("inventoryAlert");
  const body = document.getElementById("inventoryBody");
  const filters = document.getElementById("inventoryFilters");
  const prev = document.getElementById("inventoryPrev");
  const next = document.getElementById("inventoryNext");
  const selectAll = document.getElementById("selectAllRows");
  const printSelected = document.getElementById("printSelectedButton");

  const state = { page: 1, rows: [], centers: [], types: [], selected: new Map() }; // selected: id -> peripheral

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

  function sessionExpired() {
    Api.session.clear();
    Api.goToLogin("expired", "/inventory/");
  }

  /** Handles 401 / 403 for every request. Returns true when the page is leaving. */
  function leaving(result) {
    if (result.status === 401) {
      sessionExpired();
      return true;
    }
    if (result.status === 403) {
      window.location.replace(Api.homeFor(role));
      return true;
    }
    return false;
  }

  function messages(data, status) {
    return Object.values(data || {}).flat().join(" ") || `HTTP ${status}`;
  }

  // Fill every <select data-choices="status"> with the choices (keeping its first "All ..." option if any).
  document.querySelectorAll("select[data-choices]").forEach((select) => {
    const keepFirst = select.options.length && select.options[0].value === "";
    if (!keepFirst) select.replaceChildren(new Option("Choose...", ""));
    CHOICES[select.dataset.choices].forEach(([value, label]) => select.append(new Option(label, value)));
  });

  // ------------------------------------------------------------ centers

  async function loadCenters() {
    const result = await Api.request("/inventory/centers/", { auth: true });
    if (leaving(result)) return false;
    if (!result.ok) {
      Api.showAlert(alertBox, "danger", `Could not load centers. ${messages(result.data, result.status)}`);
      return false;
    }
    state.centers = result.data;
    const filter = filters.elements.center;
    const keep = filter.value;
    filter.replaceChildren(new Option("All centers", ""));
    state.centers.forEach((c) => filter.append(new Option(c.name, String(c.id))));
    filter.value = state.centers.some((c) => String(c.id) === keep) ? keep : "";
    renderCenterSummary();
    return true;
  }

  function plural(count, word) {
    return `${count} ${word}${count === 1 ? "" : "s"}`;
  }

  /** "Davao Center: 12 tables · 30 peripherals" for the center chosen in the filter. */
  function renderCenterSummary() {
    const box = document.getElementById("centerSummary");
    const center = state.centers.find((c) => String(c.id) === filters.elements.center.value);
    box.classList.toggle("d-none", !center);
    if (!center) return;
    box.replaceChildren(
      el("i", "bi bi-buildings me-2"),
      el("strong", "", center.name),
      `: ${plural(center.table_count, "table")} allocated, ${center.tables_in_use} in use by teachers · ` +
      `${plural(center.peripheral_count, "peripheral")}`
    );
    box.firstChild.setAttribute("aria-hidden", "true");
  }

  function fillCenterSelect(select, selectedId) {
    select.replaceChildren(new Option(state.centers.length ? "Choose a center..." : "Add a center first (Manage centers)", ""));
    state.centers.forEach((c) => select.append(new Option(c.name, String(c.id))));
    select.value = selectedId ? String(selectedId) : "";
  }

  // ------------------------------------------------------------ types

  async function loadTypes() {
    const result = await Api.request("/inventory/types/", { auth: true });
    if (leaving(result)) return false;
    if (!result.ok) {
      Api.showAlert(alertBox, "danger", `Could not load types. ${messages(result.data, result.status)}`);
      return false;
    }
    state.types = result.data;
    const filter = filters.elements.type;
    const keep = filter.value;
    filter.replaceChildren(new Option("All types", ""));
    state.types.forEach((t) => filter.append(new Option(t.is_active ? t.name : `${t.name} (off)`, String(t.id))));
    filter.value = state.types.some((t) => String(t.id) === keep) ? keep : "";
    return true;
  }

  /** Active types, plus the current one if it was turned off (so editing keeps it). */
  function fillTypeSelect(select, selectedId) {
    select.replaceChildren(new Option("Choose a type...", ""));
    state.types.forEach((t) => {
      if (!t.is_active && t.id !== selectedId) return;
      select.append(new Option(t.is_active ? t.name : `${t.name} (not in use)`, String(t.id)));
    });
    select.value = selectedId ? String(selectedId) : "";
  }

  async function createType(name) {
    return Api.request("/inventory/types/", { method: "POST", auth: true, body: { name } });
  }

  // ------------------------------------------------------------ list

  function query() {
    const q = new URLSearchParams();
    const f = filters.elements;
    if (f.search.value.trim()) q.set("search", f.search.value.trim());
    ["center", "type", "status", "assigned"].forEach((name) => {
      if (f[name].value) q.set(name, f[name].value);
    });
    return q;
  }

  function messageRow(text) {
    const row = el("tr");
    const cell = el("td", "text-center text-muted small py-4", text);
    cell.colSpan = 8;
    row.append(cell);
    return row;
  }

  function updateSelectionUi() {
    const count = state.selected.size;
    printSelected.disabled = count === 0;
    document.getElementById("selectedCount").textContent = count ? `(${count})` : "";
    const onPage = state.rows.filter((p) => state.selected.has(p.id)).length;
    selectAll.checked = state.rows.length > 0 && onPage === state.rows.length;
    selectAll.indeterminate = onPage > 0 && onPage < state.rows.length;
    selectAll.disabled = state.rows.length === 0;
  }

  function actionButton(className, iconName, label, onClick) {
    const button = el("button", `btn btn-sm ${className}`);
    button.type = "button";
    button.title = label;
    button.setAttribute("aria-label", label);
    button.append(icon(iconName));
    button.addEventListener("click", onClick);
    return button;
  }

  /** Name, plus who it's issued to ("Table 2 · Maria Santos") when it's at a teacher's table. */
  function nameCell(p) {
    const cell = el("td");
    cell.append(el("div", "", p.name));
    if (p.assigned_to) {
      const who = el("div", "small text-primary");
      who.append(icon("bi-person-workspace me-1"), `Table ${p.assigned_to.table_number} · ${p.assigned_to.teacher}`);
      cell.append(who);
    }
    return cell;
  }

  function render(data) {
    document.getElementById("inventoryCount").textContent = `| ${data.count} total`;
    if (!state.rows.length) {
      const filtered = [...query().keys()].length > 0;
      body.replaceChildren(messageRow(filtered ? "No peripherals match these filters." : "No peripherals yet. Add the first one."));
    } else {
      body.replaceChildren(...state.rows.map((p) => {
        const row = el("tr");
        const pick = el("td");
        const box = el("input", "form-check-input");
        box.type = "checkbox";
        box.checked = state.selected.has(p.id);
        box.setAttribute("aria-label", `Select ${p.serial_number}`);
        box.addEventListener("change", () => {
          if (box.checked) state.selected.set(p.id, p);
          else state.selected.delete(p.id);
          updateSelectionUi();
        });
        pick.append(box);

        const updated = el("td", "small text-muted");
        updated.append(el("div", "", Api.timeAgo(p.updated_at)));
        if (p.updated_by) updated.append(el("div", "", `by ${p.updated_by}`));
        updated.title = new Date(p.updated_at).toLocaleString();

        const status = el("td");
        status.append(el("span", `badge ${STATUS_BADGES[p.status] || "bg-secondary"}`, p.status_label));

        const actions = el("td", "text-end text-nowrap");
        actions.append(
          actionButton("btn-outline-dark me-1", "bi-qr-code", `Print QR for ${p.serial_number}`, () => openQr([p])),
          actionButton("btn-outline-primary me-1", "bi-pencil", `Edit ${p.serial_number}`, () => openPeripheral(p)),
          actionButton("btn-outline-warning me-1", "bi-exclamation-octagon", `Report damage: ${p.serial_number}`,
            () => openDamage(p)),
          actionButton("btn-outline-secondary me-1", "bi-clock-history", `History of ${p.serial_number}`,
            () => openHistory(p)),
          actionButton("btn-outline-danger", "bi-trash", `Delete ${p.serial_number}`, () => openDelete(p))
        );

        row.append(
          pick,
          el("td", "font-monospace small fw-semibold text-nowrap", p.serial_number),
          el("td", "small", p.center_name),
          nameCell(p),
          el("td", "small", p.type_label),
          status,
          updated,
          actions
        );
        return row;
      }));
    }
    const first = data.count ? (state.page - 1) * PAGE_SIZE + 1 : 0;
    const last = Math.min(state.page * PAGE_SIZE, data.count);
    document.getElementById("inventoryRange").textContent = data.count ? `Showing ${first}–${last} of ${data.count}` : "";
    prev.disabled = !data.previous;
    next.disabled = !data.next;
    prev.parentElement.classList.toggle("disabled", !data.previous);
    next.parentElement.classList.toggle("disabled", !data.next);
    updateSelectionUi();
  }

  let loadToken = 0;
  async function load() {
    const token = ++loadToken;
    const q = query();
    q.set("page", String(state.page));
    q.set("page_size", String(PAGE_SIZE));
    const result = await Api.request(`/inventory/peripherals/?${q}`, { auth: true });
    if (token !== loadToken) return; // a newer search is on its way
    if (leaving(result)) return;
    if (!result.ok) {
      if (result.status === 404 && state.page > 1) {
        state.page = 1; // the page emptied (e.g. after deleting its last row)
        return load();
      }
      state.rows = [];
      body.replaceChildren(messageRow("Could not load peripherals."));
      Api.showAlert(alertBox, "danger", messages(result.data, result.status));
      return;
    }
    state.rows = result.data.results;
    // Keep ticked rows fresh (e.g. after an edit), so printed labels match.
    state.rows.forEach((p) => state.selected.has(p.id) && state.selected.set(p.id, p));
    render(result.data);
  }

  function changed() {
    state.page = 1;
    load();
  }

  let searchTimer = null;
  filters.elements.search.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(changed, 300);
  });
  ["center", "type", "status", "assigned"].forEach((name) => filters.elements[name].addEventListener("change", changed));
  filters.elements.center.addEventListener("change", renderCenterSummary);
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
  selectAll.addEventListener("change", () => {
    state.rows.forEach((p) => (selectAll.checked ? state.selected.set(p.id, p) : state.selected.delete(p.id)));
    body.querySelectorAll("input[type=checkbox]").forEach((box) => (box.checked = selectAll.checked));
    updateSelectionUi();
  });
  printSelected.addEventListener("click", () => openQr([...state.selected.values()]));

  // ------------------------------------------------------------ add / edit

  const peripheralModalEl = document.getElementById("peripheralModal");
  const peripheralForm = document.getElementById("peripheralForm");
  const peripheralAlert = document.getElementById("peripheralAlert");
  let editing = null;

  async function openPeripheral(peripheral) {
    editing = peripheral;
    peripheralForm.reset();
    Api.hideAlert(peripheralAlert);
    Api.clearFieldErrors(peripheralForm);
    if (!state.centers.length) await loadCenters();
    if (!state.types.length) await loadTypes();
    closeInlineType();
    const f = peripheralForm.elements;
    document.getElementById("peripheralTitle").textContent = peripheral ? `Edit ${peripheral.serial_number}` : "Add peripheral";
    fillCenterSelect(f.center, peripheral ? peripheral.center : filters.elements.center.value);
    f.name.value = peripheral ? peripheral.name : "";
    f.serial_number.value = peripheral ? peripheral.serial_number : "";
    f.serial_number.placeholder = peripheral ? "" : "e.g. the item's own serial";
    fillTypeSelect(f.type, peripheral ? peripheral.type : null);
    f.status.value = peripheral ? peripheral.status : "working";
    document.getElementById("peripheralSerialHelp").textContent = peripheral
      ? "Leave blank to keep the current serial number."
      : "Leave blank to generate one automatically.";
    bootstrap.Modal.getOrCreateInstance(peripheralModalEl).show();
  }

  document.getElementById("addPeripheralButton").addEventListener("click", () => openPeripheral(null));

  // "+" beside Type: add a new type right in the form, then select it.
  const inlineType = document.getElementById("addTypeInline");
  const inlineToggle = document.getElementById("addTypeInlineToggle");
  const inlineName = document.getElementById("addTypeInlineName");
  const inlineError = document.getElementById("addTypeInlineError");

  function closeInlineType() {
    inlineType.classList.add("d-none");
    inlineToggle.setAttribute("aria-expanded", "false");
    inlineName.value = "";
    inlineName.classList.remove("is-invalid");
    inlineError.textContent = "";
  }

  inlineToggle.addEventListener("click", () => {
    const opening = inlineType.classList.contains("d-none");
    if (!opening) return closeInlineType();
    inlineType.classList.remove("d-none");
    inlineToggle.setAttribute("aria-expanded", "true");
    inlineName.focus();
  });

  async function saveInlineType() {
    const name = inlineName.value.trim();
    inlineName.classList.remove("is-invalid");
    if (!name) {
      inlineName.classList.add("is-invalid");
      inlineError.textContent = "Enter the type name.";
      return;
    }
    const button = document.getElementById("addTypeInlineSave");
    const restore = Api.busy(button, "");
    const result = await createType(name);
    restore();
    if (leaving(result)) return;
    if (!result.ok) {
      inlineName.classList.add("is-invalid");
      inlineError.textContent = messages(result.data, result.status);
      return;
    }
    await loadTypes();
    fillTypeSelect(peripheralForm.elements.type, result.data.id);
    Api.clearFieldErrors(peripheralForm);
    closeInlineType();
  }

  document.getElementById("addTypeInlineSave").addEventListener("click", saveInlineType);
  inlineName.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault(); // don't submit the peripheral form
      saveInlineType();
    }
  });
  Api.clearErrorsOnEdit(peripheralForm);

  peripheralForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(peripheralAlert);
    Api.clearFieldErrors(peripheralForm);
    const f = peripheralForm.elements;
    const payload = {
      center: f.center.value ? Number(f.center.value) : null,
      name: f.name.value.trim(),
      serial_number: f.serial_number.value.trim(),
      type: f.type.value,
      status: f.status.value,
    };
    const errors = {};
    if (!payload.center) errors.center = ["Choose the center."];
    if (!payload.name) errors.name = ["Enter the peripheral name."];
    if (!payload.type) errors.type = ["Choose the type."];
    if (!payload.status) errors.status = ["Choose the status."];
    if (Object.keys(errors).length) {
      Api.showFieldErrors(peripheralForm, errors);
      return;
    }
    const restore = Api.busy(document.getElementById("peripheralSubmit"), "Saving...");
    const result = await Api.request(editing ? `/inventory/peripherals/${editing.id}/` : "/inventory/peripherals/", {
      method: editing ? "PATCH" : "POST",
      auth: true,
      body: payload,
    });
    restore();
    if (leaving(result)) return;
    if (result.ok) {
      bootstrap.Modal.getOrCreateInstance(peripheralModalEl).hide();
      Api.showAlert(alertBox, "success", editing
        ? `Saved ${result.data.serial_number} (${result.data.name}).`
        : `Added ${result.data.name} with serial number ${result.data.serial_number}.`);
      if (!editing) state.page = 1;
      loadCenters(); // counts changed
      loadTypes();
      load();
      return;
    }
    const unmatched = result.status === 400 ? Api.showFieldErrors(peripheralForm, result.data) : [messages(result.data, result.status)];
    if (unmatched.length) Api.showAlert(peripheralAlert, "danger", unmatched.join(" "));
  });

  // ------------------------------------------------------------ delete

  const deleteModalEl = document.getElementById("deletePeripheralModal");
  const deleteAlert = document.getElementById("deletePeripheralAlert");
  let deleting = null;

  function openDelete(peripheral) {
    deleting = peripheral;
    Api.hideAlert(deleteAlert);
    const text = document.getElementById("deletePeripheralText");
    text.replaceChildren(
      "Delete ",
      el("strong", "font-monospace", peripheral.serial_number),
      ` (${peripheral.name}, ${peripheral.center_name})? This can't be undone.`
    );
    bootstrap.Modal.getOrCreateInstance(deleteModalEl).show();
  }

  document.getElementById("deletePeripheralConfirm").addEventListener("click", async (event) => {
    if (!deleting) return;
    const restore = Api.busy(event.currentTarget, "Deleting...");
    const result = await Api.request(`/inventory/peripherals/${deleting.id}/`, { method: "DELETE", auth: true });
    restore();
    if (leaving(result)) return;
    if (!result.ok) {
      Api.showAlert(deleteAlert, "danger", messages(result.data, result.status));
      return;
    }
    bootstrap.Modal.getOrCreateInstance(deleteModalEl).hide();
    state.selected.delete(deleting.id);
    Api.showAlert(alertBox, "success", `Deleted ${deleting.serial_number}.`);
    loadCenters();
    load();
  });

  // ------------------------------------------------------------ report damage

  const damageModalEl = document.getElementById("damageModal");
  const damageForm = document.getElementById("damageForm");
  const damageAlert = document.getElementById("damageAlert");
  const replaceToggle = document.getElementById("damageReplace");
  let damaged = null;

  function syncReplace() {
    document.getElementById("damageReplacementWrap").classList.toggle("d-none", !replaceToggle.checked);
  }

  async function openDamage(peripheral) {
    damaged = peripheral;
    damageForm.reset();
    Api.hideAlert(damageAlert);
    Api.clearFieldErrors(damageForm);
    document.getElementById("damageTitle").textContent = `Report damage: ${peripheral.serial_number}`;
    const info = document.getElementById("damageItem");
    info.replaceChildren(
      el("div", "fw-semibold", `${peripheral.name} (${peripheral.type_label})`),
      el("div", "font-monospace", peripheral.serial_number),
      el("div", "text-muted", `${peripheral.center_name} · now ${peripheral.status_label}`)
    );
    if (peripheral.assigned_to) {
      const who = el("div", "text-primary");
      who.append(icon("bi-person-workspace me-1"),
        `Issued to Table ${peripheral.assigned_to.table_number} · ${peripheral.assigned_to.teacher}`);
      info.append(who);
    }
    const issued = Boolean(peripheral.assigned_to);
    document.getElementById("damageReplaceGroup").classList.toggle("d-none", !issued);
    syncReplace();
    const select = damageForm.elements.replacement;
    select.replaceChildren(new Option("Loading...", ""));
    bootstrap.Modal.getOrCreateInstance(damageModalEl).show();
    if (!issued) return;
    const q = new URLSearchParams({ center: peripheral.center, status: "working", assigned: "no", page_size: "100" });
    const result = await Api.request(`/inventory/peripherals/?${q}`, { auth: true });
    if (leaving(result)) return;
    const spares = result.ok ? result.data.results.filter((s) => s.id !== peripheral.id) : [];
    select.replaceChildren(new Option(spares.length ? "Choose a replacement..." : "No working items in stock at this center", ""));
    // Same type first, so the obvious replacement is at the top.
    spares.sort((a, b) => (b.type === peripheral.type) - (a.type === peripheral.type) || a.serial_number.localeCompare(b.serial_number));
    spares.forEach((s) => select.append(new Option(`${s.serial_number} · ${s.name} (${s.type_label})`, String(s.id))));
  }

  replaceToggle.addEventListener("change", syncReplace);
  Api.clearErrorsOnEdit(damageForm);

  damageForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!damaged) return;
    Api.hideAlert(damageAlert);
    Api.clearFieldErrors(damageForm);
    const f = damageForm.elements;
    const payload = { peripheral: damaged.id, description: f.description.value.trim(), new_status: f.new_status.value };
    const replacing = Boolean(damaged.assigned_to) && replaceToggle.checked;
    if (!payload.description) {
      Api.showFieldErrors(damageForm, { description: ["Describe the damage (what happened, what doesn't work)."] });
      return;
    }
    if (replacing) {
      if (!f.replacement.value) {
        Api.showFieldErrors(damageForm, { replacement: ["Choose the replacement, or turn off Replace."] });
        return;
      }
      payload.replacement = Number(f.replacement.value);
    }
    const restore = Api.busy(document.getElementById("damageSubmit"), "Submitting...");
    const result = await Api.request("/inventory/damage-reports/", { method: "POST", auth: true, body: payload });
    restore();
    if (leaving(result)) return;
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(damageForm, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(damageAlert, "danger", unmatched.join(" "));
      return;
    }
    bootstrap.Modal.getOrCreateInstance(damageModalEl).hide();
    const r = result.data;
    Api.showAlert(alertBox, "success",
      `Damage report sent to the admins: ${damaged.serial_number} is now ${r.new_status_label}.` +
      (r.replacement_label ? ` Replaced by ${r.replacement_label} on Table ${r.table_number}.` : ""));
    load();
  });

  // ------------------------------------------------------------ history (inventory log)

  function logEntry(row) {
    const item = el("li", "border-start border-2 ps-2 mb-3");
    const head = el("div");
    head.append(el("strong", "", row.action_label), el("span", "text-muted",
      ` · ${new Date(row.created_at).toLocaleString()}${row.actor ? ` · ${row.actor}` : ""}`));
    item.append(head);
    Object.entries(row.changes || {}).forEach(([field, [from, to]]) => {
      const line = el("div");
      line.append(`${field}: `);
      if (from) line.append(el("span", "text-decoration-line-through text-muted", from), " → ");
      line.append(el("span", "fw-semibold", to || "(empty)"));
      item.append(line);
    });
    if (row.note) item.append(el("div", "fst-italic", row.note));
    return item;
  }

  async function openHistory(peripheral) {
    const list = document.getElementById("historyList");
    document.getElementById("historyTitle").textContent = `History: ${peripheral.serial_number} · ${peripheral.name}`;
    list.replaceChildren(el("li", "text-muted", "Loading..."));
    bootstrap.Modal.getOrCreateInstance(document.getElementById("historyModal")).show();
    const result = await Api.request(`/inventory/logs/?peripheral=${peripheral.id}&page_size=100`, { auth: true });
    if (leaving(result)) return;
    if (!result.ok) {
      list.replaceChildren(el("li", "text-danger", messages(result.data, result.status)));
      return;
    }
    list.replaceChildren(...(result.data.results.length
      ? result.data.results.map(logEntry)
      : [el("li", "text-muted", "No changes recorded yet.")]));
  }

  // ------------------------------------------------------------ manage centers

  const centersModalEl = document.getElementById("centersModal");
  const centersAlert = document.getElementById("centersAlert");
  const addCenterForm = document.getElementById("addCenterForm");

  /** After a re-render the focused button is gone; keep focus in the modal so Esc still closes it. */
  function keepFocusIn(modalEl, input) {
    if (!modalEl.contains(document.activeElement)) input.focus();
  }

  function renderCenters() {
    const list = document.getElementById("centersList");
    if (!state.centers.length) {
      list.replaceChildren(el("li", "list-group-item small text-muted", "No centers yet."));
      return;
    }
    list.replaceChildren(...state.centers.map((center) => {
      const item = el("li", "list-group-item");
      const row = el("div", "d-flex align-items-center gap-2");
      const name = el("input", "form-control form-control-sm");
      name.value = center.name;
      name.maxLength = 100;
      name.setAttribute("aria-label", `Name of ${center.name}`);
      const tablesWrap = el("div", "input-group input-group-sm flex-nowrap center-tables");
      const tables = el("input", "form-control");
      tables.type = "number";
      tables.min = "0";
      tables.max = "10000";
      tables.step = "1";
      tables.inputMode = "numeric";
      tables.value = String(center.table_count);
      tables.setAttribute("aria-label", `Tables allocated at ${center.name}`);
      tablesWrap.append(tables, el("span", "input-group-text", "tables"));
      const count = el("span", "badge bg-light text-dark border text-nowrap",
        `${center.peripheral_count} item${center.peripheral_count === 1 ? "" : "s"}`);
      count.title = `${center.tables_in_use} table${center.tables_in_use === 1 ? "" : "s"} in use by teachers`;
      const save = actionButton("btn-outline-primary", "bi-check-lg", `Save ${center.name}`, async () => {
        Api.hideAlert(centersAlert);
        name.classList.remove("is-invalid");
        tables.classList.remove("is-invalid");
        const restore = Api.busy(save, "");
        const result = await Api.request(`/inventory/centers/${center.id}/`, {
          method: "PATCH", auth: true,
          body: { name: name.value.trim(), table_count: tables.value === "" ? null : Number(tables.value) },
        });
        restore();
        if (leaving(result)) return;
        if (!result.ok) {
          (result.data && result.data.table_count ? tables : name).classList.add("is-invalid");
          feedback.textContent = messages(result.data, result.status);
          return;
        }
        Api.showAlert(centersAlert, "success",
          `Saved "${result.data.name}" (${plural(result.data.table_count, "table")}).`);
        await loadCenters();
        renderCenters();
        keepFocusIn(centersModalEl, addCenterForm.elements.name);
        load();
      });
      const remove = actionButton("btn-outline-danger", "bi-trash", `Delete ${center.name}`, async () => {
        if (!window.confirm(`Delete the center "${center.name}"?`)) return;
        Api.hideAlert(centersAlert);
        const restore = Api.busy(remove, "");
        const result = await Api.request(`/inventory/centers/${center.id}/`, { method: "DELETE", auth: true });
        restore();
        if (leaving(result)) return;
        if (!result.ok) {
          Api.showAlert(centersAlert, "danger", messages(result.data, result.status));
          return;
        }
        Api.showAlert(centersAlert, "success", `Deleted "${center.name}".`);
        await loadCenters();
        renderCenters();
        keepFocusIn(centersModalEl, addCenterForm.elements.name);
      });
      row.append(name, tablesWrap, count, save, remove);
      const feedback = el("div", "invalid-feedback d-block small");
      [name, tables].forEach((input) => input.addEventListener("input", () => {
        name.classList.remove("is-invalid");
        tables.classList.remove("is-invalid");
        feedback.textContent = "";
      }));
      item.append(row, feedback);
      return item;
    }));
  }

  document.getElementById("manageCentersButton").addEventListener("click", async () => {
    Api.hideAlert(centersAlert);
    Api.clearFieldErrors(addCenterForm);
    addCenterForm.reset();
    await loadCenters();
    renderCenters();
    bootstrap.Modal.getOrCreateInstance(centersModalEl).show();
  });
  Api.clearErrorsOnEdit(addCenterForm);

  addCenterForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(centersAlert);
    Api.clearFieldErrors(addCenterForm);
    const name = addCenterForm.elements.name.value.trim();
    const tablesValue = addCenterForm.elements.table_count.value;
    if (!name) {
      Api.showFieldErrors(addCenterForm, { name: ["Enter the center name."] });
      return;
    }
    const restore = Api.busy(document.getElementById("addCenterSubmit"), "");
    const result = await Api.request("/inventory/centers/", {
      method: "POST", auth: true, body: { name, table_count: tablesValue === "" ? 0 : Number(tablesValue) },
    });
    restore();
    if (leaving(result)) return;
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(addCenterForm, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(centersAlert, "danger", unmatched.join(" "));
      return;
    }
    addCenterForm.reset();
    Api.showAlert(centersAlert, "success",
      `Added "${result.data.name}" with ${plural(result.data.table_count, "table")}.`);
    await loadCenters();
    renderCenters();
    keepFocusIn(centersModalEl, addCenterForm.elements.name);
  });

  // ------------------------------------------------------------ manage types

  const typesModalEl = document.getElementById("typesModal");
  const typesAlert = document.getElementById("typesAlert");
  const addTypeForm = document.getElementById("addTypeForm");

  function renderTypes() {
    const list = document.getElementById("typesList");
    list.replaceChildren(...state.types.map((kind) => {
      const item = el("li", `list-group-item${kind.is_active ? "" : " bg-light"}`);
      const row = el("div", "d-flex align-items-center gap-2");
      const name = el("input", "form-control form-control-sm");
      name.value = kind.name;
      name.maxLength = 60;
      name.setAttribute("aria-label", `Name of ${kind.name}`);
      const count = el("span", "badge bg-light text-dark border text-nowrap",
        `${kind.peripheral_count} item${kind.peripheral_count === 1 ? "" : "s"}`);
      const switchWrap = el("div", "form-check form-switch mb-0");
      const active = el("input", "form-check-input");
      active.type = "checkbox";
      active.setAttribute("role", "switch");
      active.checked = kind.is_active;
      active.title = kind.is_active ? "In use" : "Turned off";
      active.setAttribute("aria-label", `${kind.name} in use`);
      switchWrap.append(active);
      const feedback = el("div", "invalid-feedback d-block small");

      const save = actionButton("btn-outline-primary", "bi-check-lg", `Save ${kind.name}`, async () => {
        Api.hideAlert(typesAlert);
        name.classList.remove("is-invalid");
        feedback.textContent = "";
        const restore = Api.busy(save, "");
        const result = await Api.request(`/inventory/types/${kind.id}/`, {
          method: "PATCH", auth: true, body: { name: name.value.trim(), is_active: active.checked },
        });
        restore();
        if (leaving(result)) return;
        if (!result.ok) {
          name.classList.add("is-invalid");
          feedback.textContent = messages(result.data, result.status);
          return;
        }
        Api.showAlert(typesAlert, "success", `Saved "${result.data.name}"${result.data.is_active ? "" : " (turned off)"}.`);
        await loadTypes();
        renderTypes();
        keepFocusIn(typesModalEl, addTypeForm.elements.name);
        load();
      });
      const remove = actionButton("btn-outline-danger", "bi-trash", `Delete ${kind.name}`, async () => {
        if (!window.confirm(`Delete the type "${kind.name}"?`)) return;
        Api.hideAlert(typesAlert);
        const restore = Api.busy(remove, "");
        const result = await Api.request(`/inventory/types/${kind.id}/`, { method: "DELETE", auth: true });
        restore();
        if (leaving(result)) return;
        if (!result.ok) {
          Api.showAlert(typesAlert, "danger", messages(result.data, result.status));
          return;
        }
        Api.showAlert(typesAlert, "success", `Deleted "${kind.name}".`);
        await loadTypes();
        renderTypes();
        keepFocusIn(typesModalEl, addTypeForm.elements.name);
      });
      name.addEventListener("input", () => {
        name.classList.remove("is-invalid");
        feedback.textContent = "";
      });
      row.append(name, count, switchWrap, save, remove);
      item.append(row, feedback);
      return item;
    }));
  }

  document.getElementById("manageTypesButton").addEventListener("click", async () => {
    Api.hideAlert(typesAlert);
    Api.clearFieldErrors(addTypeForm);
    addTypeForm.reset();
    await loadTypes();
    renderTypes();
    bootstrap.Modal.getOrCreateInstance(typesModalEl).show();
  });
  Api.clearErrorsOnEdit(addTypeForm);

  addTypeForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(typesAlert);
    Api.clearFieldErrors(addTypeForm);
    const name = addTypeForm.elements.name.value.trim();
    if (!name) {
      Api.showFieldErrors(addTypeForm, { name: ["Enter the type name."] });
      return;
    }
    const restore = Api.busy(document.getElementById("addTypeSubmit"), "");
    const result = await createType(name);
    restore();
    if (leaving(result)) return;
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(addTypeForm, result.data) : [messages(result.data, result.status)];
      if (unmatched.length) Api.showAlert(typesAlert, "danger", unmatched.join(" "));
      return;
    }
    addTypeForm.reset();
    Api.showAlert(typesAlert, "success", `Added "${result.data.name}".`);
    await loadTypes();
    renderTypes();
    keepFocusIn(typesModalEl, addTypeForm.elements.name);
  });

  // ------------------------------------------------------------ QR labels

  const SIZES = { small: 25, medium: 40, large: 60 };
  const CUSTOM_MIN = 15;
  const CUSTOM_MAX = 100;
  const SIZE_KEY = "cleveroaks.inventory.qrLabelSize";
  const QUIET_ZONE = 4; // modules of white around the code (the QR standard's minimum)
  const SVG_NS = "http://www.w3.org/2000/svg";
  const qrModalEl = document.getElementById("qrModal");
  const qrForm = document.getElementById("qrSizeForm");
  const preview = document.getElementById("qrPreview");
  const sheet = document.getElementById("qrPrintSheet");
  document.body.append(sheet); // a direct child of <body>, so the print CSS can hide everything else
  let labelItems = [];

  function readSavedSize() {
    try {
      const saved = JSON.parse(localStorage.getItem(SIZE_KEY) || "null");
      if (saved && (SIZES[saved.size] || saved.size === "custom")) return saved;
    } catch (err) {
      // storage unavailable or corrupt: use the default
    }
    return { size: "medium", custom: 40 };
  }

  function saveSize(value) {
    try {
      localStorage.setItem(SIZE_KEY, JSON.stringify(value));
    } catch (err) {
      // private mode / blocked storage: just don't remember it
    }
  }

  /** The chosen width in mm, or null while the custom value is invalid. */
  function labelWidth() {
    const size = qrForm.elements.size.value;
    if (size !== "custom") return SIZES[size];
    const value = Number(qrForm.elements.custom_width.value);
    return Number.isFinite(value) && value >= CUSTOM_MIN && value <= CUSTOM_MAX ? value : null;
  }

  /** QR code for `text` as an SVG element: medium error correction, quiet zone, crisp modules. */
  function qrSvg(text) {
    const qr = qrcode(0, "M"); // type 0 = smallest version that fits
    qr.addData(text);
    qr.make();
    const count = qr.getModuleCount();
    const size = count + QUIET_ZONE * 2;
    let path = "";
    for (let r = 0; r < count; r += 1) {
      for (let c = 0; c < count; c += 1) {
        if (qr.isDark(r, c)) path += `M${c + QUIET_ZONE} ${r + QUIET_ZONE}h1v1h-1z`;
      }
    }
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", `0 0 ${size} ${size}`);
    svg.setAttribute("shape-rendering", "crispEdges");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", `QR code: ${text}`);
    svg.classList.add("qr-code");
    const background = document.createElementNS(SVG_NS, "rect");
    background.setAttribute("width", String(size));
    background.setAttribute("height", String(size));
    background.setAttribute("fill", "#fff");
    const modules = document.createElementNS(SVG_NS, "path");
    modules.setAttribute("d", path);
    modules.setAttribute("fill", "#000");
    svg.append(background, modules);
    return svg;
  }

  function label(peripheral) {
    const box = el("div", "qr-label");
    box.append(qrSvg(peripheral.serial_number));
    box.append(el("div", "qr-label-serial", peripheral.serial_number));
    const name = el("div", "qr-label-name", peripheral.name); // shortened to one line by CSS (ellipsis)
    name.title = peripheral.name;
    box.append(name);
    return box;
  }

  function renderLabels() {
    const width = labelWidth();
    const custom = qrForm.elements.size.value === "custom";
    document.getElementById("qrCustomGroup").classList.toggle("d-none", !custom);
    const input = qrForm.elements.custom_width;
    const feedback = qrForm.querySelector('[data-error-for="custom_width"]');
    input.classList.toggle("is-invalid", custom && width === null);
    feedback.textContent = custom && width === null ? `Enter a width from ${CUSTOM_MIN} to ${CUSTOM_MAX} mm.` : "";
    document.getElementById("qrPrintButton").disabled = width === null || !labelItems.length;
    if (width === null) return;

    document.getElementById("qrSmallWarning").classList.toggle("d-none", width >= 20);
    document.getElementById("qrSummary").textContent =
      `${labelItems.length} label${labelItems.length === 1 ? "" : "s"} · ${width} mm wide`;
    preview.style.setProperty("--label-w", `${width}mm`);
    preview.replaceChildren(...labelItems.map(label));
    saveSize({ size: qrForm.elements.size.value, custom: Number(input.value) || 40 });
  }

  function openQr(items) {
    labelItems = items.filter(Boolean);
    if (!labelItems.length) return;
    if (typeof qrcode !== "function") {
      Api.showAlert(alertBox, "danger", "The QR code library didn't load. Reload the page and try again.");
      return;
    }
    const saved = readSavedSize();
    qrForm.elements.size.value = saved.size;
    qrForm.elements.custom_width.value = String(saved.custom || 40);
    document.getElementById("qrTitle").textContent =
      `Print QR labels (${labelItems.length})`;
    renderLabels();
    bootstrap.Modal.getOrCreateInstance(qrModalEl).show();
  }

  qrForm.addEventListener("change", renderLabels);
  qrForm.elements.custom_width.addEventListener("input", renderLabels);
  qrForm.addEventListener("submit", (event) => event.preventDefault());

  document.getElementById("qrPrintButton").addEventListener("click", () => {
    const width = labelWidth();
    if (width === null || !labelItems.length) return;
    sheet.style.setProperty("--label-w", `${width}mm`);
    sheet.replaceChildren(...labelItems.map(label));
    document.body.classList.add("qr-printing");
    window.print();
  });
  window.addEventListener("afterprint", () => {
    document.body.classList.remove("qr-printing");
    sheet.replaceChildren();
  });

  // ------------------------------------------------------------ start

  (async () => {
    const [centersOk, typesOk] = await Promise.all([loadCenters(), loadTypes()]);
    // Filters from the URL, e.g. /inventory/?center=2&status=defective (links from Inventory Summary).
    const initial = new URLSearchParams(window.location.search);
    ["search", "center", "type", "status", "assigned"].forEach((name) => {
      const value = initial.get(name);
      const field = filters.elements[name];
      if (value && field && (field.tagName !== "SELECT" || [...field.options].some((o) => o.value === value))) {
        field.value = value;
      }
    });
    renderCenterSummary();
    if (centersOk && typesOk) load();
  })();
})();
