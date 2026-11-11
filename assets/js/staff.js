/**
 * Staff Accounts (admins only): lists HR, IT Specialist and Admin accounts
 * from GET /api/admin/users/?role=hr,it_specialist,admin with search,
 * filters and paging, and creates accounts from the "Add Staff" modal
 * (POST /api/admin/users/). Positions (job titles such as CEO) each carry an
 * access level; choosing one sets the account's role (/api/admin/positions/).
 * layout.js handles login and the header.
 */
(function () {
  "use strict";

  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  if (current.user && current.user.role !== "admin") {
    window.location.replace(Api.homeFor(current.user.role));
    return;
  }

  const PAGE_SIZE = 10;
  const ROLE_BADGES = { hr: "bg-success", it_specialist: "bg-info text-dark", admin: "bg-dark" };

  const alertBox = document.getElementById("staffAlert");
  const tableBody = document.getElementById("staffTableBody");
  const countLabel = document.getElementById("staffCount");
  const rangeLabel = document.getElementById("staffRange");
  const prevButton = document.getElementById("staffPrev");
  const nextButton = document.getElementById("staffNext");
  const filters = document.getElementById("staffFilters");

  const state = { page: 1, highlightId: null };
  let positions = []; // [{id, name, access_role, access_role_label, is_active, users}]

  async function loadPositions() {
    const result = await Api.request("/admin/positions/", { auth: true });
    positions = result.ok ? result.data : [];
    return positions;
  }

  /** Active positions (+ the selected one if it was turned off) as "CEO (Admin)". */
  function fillPositionSelect(select, selectedId, placeholder) {
    select.replaceChildren(new Option(placeholder, ""));
    positions.forEach((p) => {
      if (!p.is_active && p.id !== selectedId) return;
      select.append(new Option(`${p.name} (${p.access_role_label}${p.is_active ? "" : ", not in use"})`, String(p.id)));
    });
    select.value = selectedId ? String(selectedId) : "";
  }

  // ------------------------------------------------------------ helpers

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function formatDate(value) {
    return new Date(value).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  }

  function messageRow(text) {
    const row = el("tr");
    const cell = el("td", "text-center text-muted small py-4", text);
    cell.colSpan = 6;
    row.append(cell);
    return row;
  }

  // ------------------------------------------------------------ list

  function render(data) {
    tableBody.replaceChildren();
    countLabel.textContent = `| ${data.count} total`;

    if (!data.results.length) {
      tableBody.append(messageRow("No staff accounts match these filters."));
    }

    data.results.forEach((user) => {
      const row = el("tr");
      if (user.id === state.highlightId) row.className = "table-success";

      const name = el("td", "fw-semibold", [user.first_name, user.last_name].filter(Boolean).join(" ") || "—");
      if (current.user && user.id === current.user.id) name.append(" ", el("span", "badge bg-light text-dark border", "You"));

      const role = positionCell(user);

      const status = el("td");
      status.append(el("span", `badge ${user.is_active ? "bg-success" : "bg-secondary"}`, user.is_active ? "Active" : "Inactive"));

      const added = el("td", "small text-muted", formatDate(user.date_joined));
      const lastLogin = el("td", "small text-muted", user.last_login ? Api.timeAgo(user.last_login) : "Never");
      if (user.last_login) lastLogin.title = new Date(user.last_login).toLocaleString();

      row.append(name, el("td", "small", user.email), role, status, added, lastLogin);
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

  /** Position (job title) and access level, with an inline "Change". */
  function positionCell(user) {
    const cell = el("td");
    const show = (refocus) => {
      cell.replaceChildren();
      if (user.position) cell.append(el("div", "fw-semibold small", user.position.name));
      const line = el("div", "d-flex align-items-center gap-2");
      line.append(el("span", `badge ${ROLE_BADGES[user.role] || "bg-secondary"}`, Api.ROLE_LABELS[user.role] || user.role));
      const change = el("button", "btn btn-link btn-sm p-0", user.position ? "Change" : "Set position");
      change.type = "button";
      change.addEventListener("click", edit);
      line.append(change);
      cell.append(line);
      if (refocus) change.focus();
    };
    const edit = async () => {
      await loadPositions();
      const group = el("div", "input-group input-group-sm");
      const select = el("select", "form-select");
      select.setAttribute("aria-label", `Position of ${user.email}`);
      fillPositionSelect(select, user.position ? user.position.id : null, "No position");
      const save = el("button", "btn btn-primary", "Save");
      save.type = "button";
      const cancel = el("button", "btn btn-outline-secondary", "Cancel");
      cancel.type = "button";
      const error = el("div", "small text-danger mt-1");
      group.append(select, save, cancel);
      cell.replaceChildren(group, error);
      select.focus();
      cancel.addEventListener("click", () => show(true));
      save.addEventListener("click", async () => {
        const restore = Api.busy(save, "");
        const result = await Api.request(`/admin/users/${user.id}/position/`, {
          method: "PATCH", auth: true, body: { position: select.value ? Number(select.value) : null },
        });
        restore();
        if (!result.ok) {
          error.textContent = Object.values(result.data || {}).flat().join(" ") || `HTTP ${result.status}`;
          return;
        }
        Object.assign(user, { position: result.data.position, role: result.data.role });
        show(true);
        Api.showAlert(alertBox, "success", `${user.first_name} ${user.last_name} is now ` +
          `${result.data.position ? result.data.position.name + " (" : ""}${Api.ROLE_LABELS[result.data.role]} access${result.data.position ? ")" : ""}.`);
      });
    };
    show(false);
    return cell;
  }

  let requestId = 0;

  async function load() {
    const query = new URLSearchParams({
      page: state.page,
      page_size: PAGE_SIZE,
      role: filters.elements.role.value,
      ordering: "-date_joined",
    });
    const search = filters.elements.search.value.trim();
    if (search) query.set("search", search);
    if (filters.elements.is_active.value) query.set("is_active", filters.elements.is_active.value);

    const thisRequest = ++requestId;
    const { ok, status, data } = await Api.request(`/admin/users/?${query}`, { auth: true });
    if (thisRequest !== requestId) return; // a newer search is already on its way

    if (status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/staff/");
      return;
    }
    if (status === 403) {
      window.location.replace("/dashboard/");
      return;
    }
    if (status === 404 && state.page > 1) {
      // The page no longer exists (e.g. fewer results after filtering).
      state.page = 1;
      load();
      return;
    }
    if (!ok) {
      tableBody.replaceChildren(messageRow("Could not load staff accounts."));
      Api.showAlert(alertBox, "danger", data.detail || `Could not load staff accounts (HTTP ${status}).`);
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
  [filters.elements.role, filters.elements.is_active].forEach((select) =>
    select.addEventListener("change", () => {
      state.page = 1;
      load();
    })
  );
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

  // ------------------------------------------------------------ add staff (modal)

  const modalElement = document.getElementById("addStaffModal");
  const createForm = document.getElementById("createUserForm");
  const createAlert = document.getElementById("createAlert");
  const fields = createForm.elements;

  Api.clearErrorsOnEdit(createForm);
  fields.contact_number.addEventListener("input", () => {
    fields.contact_number.value = fields.contact_number.value.replace(/\D/g, "").slice(0, 11);
  });
  modalElement.addEventListener("show.bs.modal", async () => {
    await loadPositions();
    fillPositionSelect(fields.position, null, "No position (choose an access level)");
    syncAccess();
  });
  modalElement.addEventListener("shown.bs.modal", () => fields.first_name.focus());

  // A chosen position decides the access level (shown, not editable).
  function syncAccess() {
    const position = positions.find((p) => String(p.id) === fields.position.value);
    fields.role.disabled = Boolean(position);
    if (position) fields.role.value = position.access_role;
    document.getElementById("newRoleHint").textContent = position
      ? `Set by the position: ${position.name} has ${position.access_role_label} access.`
      : "What they can do in the system.";
  }
  fields.position.addEventListener("change", syncAccess);

  const inline = document.getElementById("addPositionInline");
  const inlineToggle = document.getElementById("addPositionToggle");
  const inlineName = document.getElementById("inlinePositionName");
  const inlineError = document.getElementById("inlinePositionError");
  inlineToggle.addEventListener("click", () => {
    const opening = inline.classList.contains("d-none");
    inline.classList.toggle("d-none", !opening);
    inlineToggle.setAttribute("aria-expanded", String(opening));
    inlineError.textContent = "";
    if (opening) inlineName.focus();
  });
  async function saveInlinePosition() {
    const name = inlineName.value.trim();
    if (!name) {
      inlineError.textContent = "Enter the position name.";
      return;
    }
    const button = document.getElementById("inlinePositionSave");
    const restore = Api.busy(button, "");
    const result = await Api.request("/admin/positions/", {
      method: "POST", auth: true,
      body: { name, access_role: document.getElementById("inlinePositionAccess").value },
    });
    restore();
    if (!result.ok) {
      inlineError.textContent = Object.values(result.data || {}).flat().join(" ") || `HTTP ${result.status}`;
      return;
    }
    await loadPositions();
    fillPositionSelect(fields.position, result.data.id, "No position (choose an access level)");
    syncAccess();
    inlineName.value = "";
    inline.classList.add("d-none");
    inlineToggle.setAttribute("aria-expanded", "false");
  }
  document.getElementById("inlinePositionSave").addEventListener("click", saveInlinePosition);
  inlineName.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault(); // don't submit the Add Staff form
      saveInlinePosition();
    }
  });
  modalElement.addEventListener("hidden.bs.modal", () => {
    createForm.reset();
    fields.role.disabled = false;
    inline.classList.add("d-none");
    Api.clearFieldErrors(createForm);
    Api.hideAlert(createAlert);
  });

  createForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(createAlert);
    Api.clearFieldErrors(createForm);

    const errors = {};
    ["first_name", "last_name", "email", "password", "confirm_password"].forEach((name) => {
      if (!fields[name].value.trim()) errors[name] = ["This field is required."];
    });
    if (!fields.position.value && !fields.role.value) errors.role = ["Choose a position or an access level."];
    if (!errors.email && fields.email.validity.typeMismatch) errors.email = ["Enter a valid email address."];
    const contact = fields.contact_number.value.trim();
    if (contact && !/^09\d{9}$/.test(contact)) {
      errors.contact_number = ["Enter an 11-digit mobile number starting with 09 (digits only)."];
    }
    if (!errors.confirm_password && fields.password.value !== fields.confirm_password.value) {
      errors.confirm_password = ["Passwords do not match."];
    }
    if (Object.keys(errors).length) {
      Api.showFieldErrors(createForm, errors);
      return;
    }

    const body = {
      first_name: fields.first_name.value.trim(),
      last_name: fields.last_name.value.trim(),
      email: fields.email.value.trim(),
      password: fields.password.value,
      confirm_password: fields.confirm_password.value,
    };
    if (contact) body.contact_number = contact;
    if (fields.position.value) body.position = Number(fields.position.value);
    else body.role = fields.role.value;

    const restore = Api.busy(createForm.querySelector('button[type="submit"]'), "Creating...");
    const { ok, status, data } = await Api.request("/admin/users/", { method: "POST", auth: true, body });
    restore();

    if (ok) {
      bootstrap.Modal.getOrCreateInstance(modalElement).hide();
      Api.showAlert(
        alertBox,
        "success",
        `Created ${data.position ? `${data.position.name} (${Api.ROLE_LABELS[data.role]} access)` : Api.ROLE_LABELS[data.role]} ` +
          `account for ${data.first_name} ${data.last_name} (${data.email}).`
      );
      // Show the new account at the top of an unfiltered list.
      filters.reset();
      state.page = 1;
      state.highlightId = data.id;
      load();
    } else if (status === 400) {
      const unmatched = Api.showFieldErrors(createForm, data);
      Api.showAlert(createAlert, "danger", unmatched.length ? unmatched.join(" ") : "Please correct the highlighted fields.");
    } else if (status === 403) {
      Api.showAlert(createAlert, "danger", "Only admins can create accounts.");
    } else {
      Api.showAlert(createAlert, "danger", data.detail || `Could not create the account (HTTP ${status}).`);
    }
  });

  load();
  // ------------------------------------------------------------ positions (modal)

  const positionsModal = document.getElementById("positionsModal");
  const positionsAlert = document.getElementById("positionsAlert");
  const addPositionForm = document.getElementById("addPositionForm");
  const ACCESS = [["admin", "Admin"], ["hr", "HR"], ["it_specialist", "IT Specialist"]];

  function renderPositions() {
    const list = document.getElementById("positionsList");
    if (!positions.length) {
      list.replaceChildren(el("li", "list-group-item small text-muted", "No positions yet."));
      return;
    }
    list.replaceChildren(...positions.map((p) => {
      const item = el("li", `list-group-item${p.is_active ? "" : " bg-light"}`);
      const row = el("div", "d-flex flex-wrap align-items-center gap-2");
      const name = el("input", "form-control form-control-sm flex-grow-1");
      name.style.minWidth = "10rem";
      name.style.width = "auto";
      name.value = p.name;
      name.maxLength = 80;
      name.setAttribute("aria-label", `Name of ${p.name}`);
      const access = el("select", "form-select form-select-sm w-auto");
      access.setAttribute("aria-label", `Access level of ${p.name}`);
      ACCESS.forEach(([value, label]) => access.append(new Option(label, value)));
      access.value = p.access_role;
      const count = el("span", "badge bg-light text-dark border", `${p.users} staff`);
      const switchWrap = el("div", "form-check form-switch mb-0");
      const active = el("input", "form-check-input");
      active.type = "checkbox";
      active.setAttribute("role", "switch");
      active.checked = p.is_active;
      active.setAttribute("aria-label", `${p.name} in use`);
      switchWrap.append(active);
      const save = el("button", "btn btn-outline-primary btn-sm", "Save");
      save.type = "button";
      const error = el("div", "small text-danger w-100");
      save.addEventListener("click", async () => {
        Api.hideAlert(positionsAlert);
        error.textContent = "";
        if (access.value !== p.access_role && p.users &&
            !window.confirm(`Change ${p.name} to ${ACCESS.find((a) => a[0] === access.value)[1]} access for all ${p.users} staff in it?`)) {
          return;
        }
        const restore = Api.busy(save, "");
        const result = await Api.request(`/admin/positions/${p.id}/`, {
          method: "PATCH", auth: true, body: { name: name.value.trim(), access_role: access.value, is_active: active.checked },
        });
        restore();
        if (!result.ok) {
          error.textContent = Object.values(result.data || {}).flat().join(" ") || `HTTP ${result.status}`;
          return;
        }
        Api.showAlert(positionsAlert, "success", `Saved "${result.data.name}" (${result.data.access_role_label} access).`);
        await loadPositions();
        renderPositions();
        addPositionForm.elements.name.focus(); // keep focus in the modal so Esc still closes it
        load();
      });
      row.append(name, access, count, switchWrap, save, error);
      item.append(row);
      return item;
    }));
  }

  document.getElementById("positionsButton").addEventListener("click", async () => {
    Api.hideAlert(positionsAlert);
    Api.clearFieldErrors(addPositionForm);
    addPositionForm.reset();
    await loadPositions();
    renderPositions();
    bootstrap.Modal.getOrCreateInstance(positionsModal).show();
  });
  Api.clearErrorsOnEdit(addPositionForm);

  addPositionForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    Api.hideAlert(positionsAlert);
    Api.clearFieldErrors(addPositionForm);
    const name = addPositionForm.elements.name.value.trim();
    if (!name) {
      Api.showFieldErrors(addPositionForm, { name: ["Enter the position name."] });
      return;
    }
    const restore = Api.busy(document.getElementById("addPositionSubmit"), "");
    const result = await Api.request("/admin/positions/", {
      method: "POST", auth: true, body: { name, access_role: addPositionForm.elements.access_role.value },
    });
    restore();
    if (!result.ok) {
      const unmatched = result.status === 400 ? Api.showFieldErrors(addPositionForm, result.data) : [`HTTP ${result.status}`];
      if (unmatched.length) Api.showAlert(positionsAlert, "danger", unmatched.join(" "));
      return;
    }
    addPositionForm.reset();
    Api.showAlert(positionsAlert, "success", `Added "${result.data.name}" with ${result.data.access_role_label} access.`);
    await loadPositions();
    renderPositions();
    addPositionForm.elements.name.focus();
  });
})();
