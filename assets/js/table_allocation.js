/**
 * "Table & Equipment": give a teacher one table at a center and issue that
 * center's peripherals to it (/api/inventory/allocations/). Used in the Hired
 * Teachers profile panel and on the applicant progress page (HR, IT, admin).
 *
 *   TableAllocation.mount(container, { teacherId, teacherName, onExpired, onChange })
 *
 * The allocate/change and release modals are created here once per page.
 * The API enforces every rule (free table, same center, Working items...).
 */
(function () {
  "use strict";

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

  function formatDate(value) {
    return value ? new Date(value).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "";
  }

  function messages(data, status) {
    return Object.values(data || {}).flat().join(" ") || `HTTP ${status}`;
  }

  const STATUS_BADGES = {
    working: "bg-success",
    defective: "bg-danger",
    under_repair: "bg-warning text-dark",
    missing: "bg-dark",
    retired: "bg-secondary",
  };

  // Modals opened above an offcanvas (the teacher panel): pause its focus trap
  // so typing and Esc reach the modal. Internal to the vendored Bootstrap 5.3.3.
  function pauseOffcanvasWhileOpen(modal) {
    const paused = [];
    modal.addEventListener("show.bs.modal", () => {
      document.querySelectorAll(".offcanvas.show").forEach((panel) => {
        const instance = bootstrap.Offcanvas.getInstance(panel);
        if (instance && instance._focustrap) {
          instance._focustrap.deactivate();
          paused.push(instance._focustrap);
        }
      });
    });
    modal.addEventListener("hidden.bs.modal", () => paused.splice(0).forEach((trap) => trap.activate()));
  }

  // ------------------------------------------------------------ modals (built once)

  function buildModals() {
    const wrap = document.createElement("div");
    wrap.innerHTML = `
      <div class="modal fade" id="allocationModal" tabindex="-1" aria-labelledby="allocationTitle" aria-hidden="true">
        <div class="modal-dialog modal-dialog-centered modal-lg modal-dialog-scrollable">
          <div class="modal-content">
            <form id="allocationForm" novalidate>
              <div class="modal-header">
                <h5 class="modal-title" id="allocationTitle">Allocate a table</h5>
                <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
              </div>
              <div class="modal-body">
                <div id="allocationAlert" class="alert d-none" role="alert" aria-live="polite"></div>
                <div class="row g-3">
                  <div class="col-md-7">
                    <label for="allocationCenter" class="form-label">Center</label>
                    <select id="allocationCenter" name="center" class="form-select" required></select>
                    <div class="invalid-feedback" data-error-for="center"></div>
                    <div class="form-text d-none" id="allocationCenterHint">To move to another center, release this table and allocate a new one.</div>
                  </div>
                  <div class="col-md-5">
                    <label for="allocationTable" class="form-label">Table</label>
                    <select id="allocationTable" name="table_number" class="form-select" required></select>
                    <div class="invalid-feedback" data-error-for="table_number"></div>
                  </div>
                  <div class="col-12">
                    <div class="d-flex flex-wrap align-items-center justify-content-between gap-2 mb-1">
                      <span class="form-label mb-0" id="allocationItemsLabel">Peripherals to issue</span>
                      <span class="small text-muted" id="allocationItemsCount"></span>
                    </div>
                    <input type="search" class="form-control form-control-sm mb-2" id="allocationItemsSearch"
                           placeholder="Filter by serial, name or type" aria-label="Filter peripherals">
                    <div class="allocation-items border rounded" id="allocationItems" role="group" aria-labelledby="allocationItemsLabel"></div>
                    <input type="hidden" name="peripherals">
                    <div class="invalid-feedback d-block" data-error-for="peripherals"></div>
                    <div class="form-text">Only Working items at this center that aren't issued to someone else are listed.</div>
                  </div>
                </div>
              </div>
              <div class="modal-footer">
                <button type="button" class="btn btn-outline-secondary" data-bs-dismiss="modal">Cancel</button>
                <button type="submit" class="btn btn-primary" id="allocationSubmit">Save</button>
              </div>
            </form>
          </div>
        </div>
      </div>

      <div class="modal fade" id="releaseModal" tabindex="-1" aria-labelledby="releaseTitle" aria-hidden="true">
        <div class="modal-dialog modal-dialog-centered">
          <div class="modal-content">
            <form id="releaseForm" novalidate>
              <div class="modal-header">
                <h5 class="modal-title" id="releaseTitle">Release table</h5>
                <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
              </div>
              <div class="modal-body">
                <div id="releaseAlert" class="alert d-none" role="alert" aria-live="polite"></div>
                <p class="small" id="releaseText"></p>
                <label for="releaseReason" class="form-label">Reason</label>
                <textarea id="releaseReason" name="reason" class="form-control" rows="3" maxlength="1000"
                          placeholder="e.g. Resigned, moved to another center"></textarea>
                <div class="invalid-feedback" data-error-for="reason"></div>
              </div>
              <div class="modal-footer">
                <button type="button" class="btn btn-outline-secondary" data-bs-dismiss="modal">Cancel</button>
                <button type="submit" class="btn btn-danger" id="releaseSubmit">Release</button>
              </div>
            </form>
          </div>
        </div>
      </div>`;
    document.body.append(...wrap.children);
    pauseOffcanvasWhileOpen(document.getElementById("allocationModal"));
    pauseOffcanvasWhileOpen(document.getElementById("releaseModal"));
  }

  let built = false;
  let active = null; // { mounted, current }
  let options = null; // last /allocations/options/ response
  let chosen = new Set();

  function ensureModals() {
    if (built) return;
    built = true;
    buildModals();
    const form = document.getElementById("allocationForm");
    Api.clearErrorsOnEdit(form);
    form.elements.center.addEventListener("change", () => loadCenterItems(Number(form.elements.center.value) || null));
    document.getElementById("allocationItemsSearch").addEventListener("input", renderItems);
    form.addEventListener("submit", submitAllocation);
    document.getElementById("releaseForm").addEventListener("submit", submitRelease);
  }

  function fillTables(center, selected) {
    const select = document.getElementById("allocationForm").elements.table_number;
    select.replaceChildren();
    if (!center) {
      select.append(new Option("Choose a center first", ""));
      select.disabled = true;
      return;
    }
    if (!center.table_count) {
      select.append(new Option("No tables set for this center", ""));
      select.disabled = true;
      return;
    }
    select.disabled = false;
    select.append(new Option(center.free_tables.length ? "Choose a table..." : "No free tables", ""));
    center.free_tables.forEach((n) => select.append(new Option(`Table ${n}`, String(n))));
    select.value = selected && center.free_tables.includes(selected) ? String(selected) : "";
  }

  function renderItems() {
    const box = document.getElementById("allocationItems");
    const query = document.getElementById("allocationItemsSearch").value.trim().toLowerCase();
    const items = (options && options.peripherals) || [];
    document.getElementById("allocationItemsCount").textContent = `${chosen.size} selected`;
    if (!items.length) {
      box.replaceChildren(el("div", "small text-muted p-3",
        options && options.peripherals ? "No available peripherals at this center." : "Choose a center to see its peripherals."));
      return;
    }
    const shown = items.filter((p) =>
      !query || `${p.serial_number} ${p.name} ${p.type_label}`.toLowerCase().includes(query));
    if (!shown.length) {
      box.replaceChildren(el("div", "small text-muted p-3", "No peripherals match the filter."));
      return;
    }
    box.replaceChildren(...shown.map((p) => {
      const row = el("label", "allocation-item d-flex align-items-center gap-2 px-3 py-2");
      const box2 = el("input", "form-check-input mt-0");
      box2.type = "checkbox";
      box2.checked = chosen.has(p.id);
      box2.addEventListener("change", () => {
        if (box2.checked) chosen.add(p.id);
        else chosen.delete(p.id);
        document.getElementById("allocationItemsCount").textContent = `${chosen.size} selected`;
      });
      const text = el("div", "flex-grow-1 min-w-0");
      const top = el("div", "text-truncate");
      top.append(el("span", "badge bg-light text-dark border me-2", p.type_label), p.name);
      text.append(top, el("div", "small font-monospace text-muted", p.serial_number));
      row.append(box2, text);
      if (p.status !== "working") row.append(el("span", `badge ${STATUS_BADGES[p.status] || "bg-secondary"}`, p.status_label));
      return row;
    }));
  }

  async function loadCenterItems(centerId, selectedTable) {
    const teacherQuery = active.current ? `&teacher=${active.mounted.teacherId}` : "";
    const result = await Api.request(
      `/inventory/allocations/options/?${centerId ? `center=${centerId}` : ""}${teacherQuery}`, { auth: true }
    );
    if (result.status === 401) return active.mounted.expired();
    if (!result.ok) {
      Api.showAlert(document.getElementById("allocationAlert"), "danger", messages(result.data, result.status));
      return;
    }
    options = result.data;
    if (!active.current) chosen = new Set(); // new center: start with nothing chosen
    const center = options.centers.find((c) => c.id === centerId);
    fillTables(center, selectedTable);
    renderItems();
  }

  async function openAllocation(mounted, current) {
    ensureModals();
    active = { mounted, current };
    const form = document.getElementById("allocationForm");
    form.reset();
    Api.hideAlert(document.getElementById("allocationAlert"));
    Api.clearFieldErrors(form);
    document.getElementById("allocationTitle").textContent = current
      ? `Change table / equipment: ${mounted.teacherName}`
      : `Allocate a table: ${mounted.teacherName}`;
    chosen = new Set(current ? current.peripherals.map((p) => p.id) : []);
    options = null;

    const first = await Api.request(
      `/inventory/allocations/options/${current ? `?center=${current.center.id}&teacher=${mounted.teacherId}` : ""}`, { auth: true }
    );
    if (first.status === 401) return mounted.expired();
    if (!first.ok) {
      Api.showAlert(mounted.alertBox, "danger", `Could not load centers. ${messages(first.data, first.status)}`);
      return;
    }
    options = first.data;
    const select = form.elements.center;
    select.replaceChildren(new Option(options.centers.length ? "Choose a center..." : "No centers yet (add them in Inventory)", ""));
    options.centers.forEach((c) => {
      const label = c.table_count ? `${c.name} (${c.free_tables.length} of ${c.table_count} tables free)` : `${c.name} (no tables set)`;
      select.append(new Option(label, String(c.id)));
    });
    select.disabled = Boolean(current);
    document.getElementById("allocationCenterHint").classList.toggle("d-none", !current);
    if (current) {
      select.value = String(current.center.id);
      fillTables(options.centers.find((c) => c.id === current.center.id), current.table_number);
    } else {
      fillTables(null);
    }
    document.getElementById("allocationItemsSearch").value = "";
    renderItems();
    bootstrap.Modal.getOrCreateInstance(document.getElementById("allocationModal")).show();
  }

  async function submitAllocation(event) {
    event.preventDefault();
    if (!active) return;
    const form = document.getElementById("allocationForm");
    const alertBox = document.getElementById("allocationAlert");
    Api.hideAlert(alertBox);
    Api.clearFieldErrors(form);
    const { mounted, current } = active;
    const center = Number(form.elements.center.value) || null;
    const table = Number(form.elements.table_number.value) || null;
    const errors = {};
    if (!current && !center) errors.center = ["Choose the center."];
    if (!table) errors.table_number = ["Choose the table."];
    if (Object.keys(errors).length) {
      Api.showFieldErrors(form, errors);
      return;
    }
    const peripherals = [...chosen];
    const restore = Api.busy(document.getElementById("allocationSubmit"), "Saving...");
    const result = current
      ? await Api.request(`/inventory/allocations/${current.id}/`, {
        method: "PATCH", auth: true, body: { table_number: table, peripherals },
      })
      : await Api.request("/inventory/allocations/", {
        method: "POST", auth: true, body: { teacher: mounted.teacherId, center, table_number: table, peripherals },
      });
    restore();
    if (result.status === 401) return mounted.expired();
    if (result.ok) {
      bootstrap.Modal.getOrCreateInstance(document.getElementById("allocationModal")).hide();
      const a = result.data.current;
      mounted.apply(result.data,
        `${current ? "Updated" : "Allocated"}: ${a.center.name}, Table ${a.table_number}, ` +
        `${a.peripherals.length} peripheral${a.peripherals.length === 1 ? "" : "s"}.`);
      return;
    }
    const unmatched = result.status === 400 ? Api.showFieldErrors(form, result.data) : [messages(result.data, result.status)];
    if (unmatched.length) Api.showAlert(alertBox, "danger", unmatched.join(" "));
  }

  function openRelease(mounted, current) {
    ensureModals();
    active = { mounted, current };
    const form = document.getElementById("releaseForm");
    form.reset();
    Api.hideAlert(document.getElementById("releaseAlert"));
    Api.clearFieldErrors(form);
    document.getElementById("releaseText").textContent =
      `${mounted.teacherName} will no longer have Table ${current.table_number} at ${current.center.name}. ` +
      `${current.peripherals.length ? `The ${current.peripherals.length} issued peripheral${current.peripherals.length === 1 ? "" : "s"} go back to stock.` : ""}`;
    bootstrap.Modal.getOrCreateInstance(document.getElementById("releaseModal")).show();
  }

  async function submitRelease(event) {
    event.preventDefault();
    if (!active) return;
    const form = document.getElementById("releaseForm");
    Api.clearFieldErrors(form);
    const reason = form.elements.reason.value.trim();
    if (!reason) {
      Api.showFieldErrors(form, { reason: ["A reason is required."] });
      return;
    }
    const { mounted, current } = active;
    const restore = Api.busy(document.getElementById("releaseSubmit"), "Releasing...");
    const result = await Api.request(`/inventory/allocations/${current.id}/release/`, {
      method: "POST", auth: true, body: { reason },
    });
    restore();
    if (result.status === 401) return mounted.expired();
    if (result.ok) {
      bootstrap.Modal.getOrCreateInstance(document.getElementById("releaseModal")).hide();
      mounted.apply(result.data, `Released Table ${current.table_number} at ${current.center.name}.`);
      return;
    }
    const unmatched = result.status === 400 ? Api.showFieldErrors(form, result.data) : [messages(result.data, result.status)];
    if (unmatched.length) Api.showAlert(document.getElementById("releaseAlert"), "danger", unmatched.join(" "));
  }

  // ------------------------------------------------------------ the section

  function itemRow(p) {
    const row = el("li", "d-flex align-items-center gap-2 py-1");
    row.append(icon("bi-pc-display-horizontal text-muted"));
    const text = el("div", "flex-grow-1 min-w-0");
    const top = el("div", "text-truncate small");
    top.append(el("span", "badge bg-light text-dark border me-2", p.type_label), p.name);
    text.append(top, el("div", "small font-monospace text-muted", p.serial_number));
    row.append(text);
    if (p.status !== "working") row.append(el("span", `badge ${STATUS_BADGES[p.status] || "bg-secondary"}`, p.status_label));
    return row;
  }

  function mount(container, opts) {
    const alertBox = el("div", "alert d-none small");
    alertBox.setAttribute("role", "alert");
    const body = el("div");
    const historyWrap = el("div", "mt-2");
    container.replaceChildren(alertBox, body, historyWrap);
    let data = null;

    const mounted = {
      teacherId: opts.teacherId,
      teacherName: opts.teacherName || "this teacher",
      alertBox,
      expired: () => opts.onExpired && opts.onExpired(),
      apply(result, message) {
        data = result;
        render();
        if (message) Api.showAlert(alertBox, "success", message);
        if (opts.onChange) opts.onChange(data);
      },
    };

    function render() {
      const current = data.current;
      if (current) {
        const card = el("div", "border rounded p-3 allocation-card");
        const head = el("div", "d-flex flex-wrap align-items-start gap-2");
        const title = el("div", "flex-grow-1");
        const where = el("div", "fw-semibold");
        where.append(icon("bi-geo-alt text-primary me-1"), `${current.center.name} · `,
          el("span", "badge bg-primary fs-6", `Table ${current.table_number}`));
        title.append(where, el("div", "small text-muted",
          `Allocated ${formatDate(current.assigned_at)}${current.assigned_by ? ` by ${current.assigned_by}` : ""}`));
        head.append(title);
        card.append(head);

        const heading = el("div", "small fw-semibold mt-3 mb-1",
          `Issued peripherals (${current.peripherals.length})`);
        card.append(heading);
        if (current.peripherals.length) {
          const list = el("ul", "list-unstyled mb-0");
          list.append(...current.peripherals.map(itemRow));
          card.append(list);
        } else {
          card.append(el("div", "small text-muted", "None issued yet."));
        }

        const actions = el("div", "d-flex flex-wrap gap-2 mt-3");
        const change = el("button", "btn btn-outline-primary btn-sm");
        change.type = "button";
        change.append(icon("bi-pencil"), " Change table / equipment");
        change.addEventListener("click", () => openAllocation(mounted, current));
        const free = el("button", "btn btn-outline-danger btn-sm ms-auto");
        free.type = "button";
        free.append(icon("bi-box-arrow-left"), " Release");
        free.addEventListener("click", () => openRelease(mounted, current));
        actions.append(change, free);
        card.append(actions);
        body.replaceChildren(card);
      } else if (data.eligible) {
        const box = el("div", "d-flex flex-wrap align-items-center gap-2");
        box.append(el("span", "small text-muted flex-grow-1", "No table allocated yet."));
        const allocate = el("button", "btn btn-primary btn-sm");
        allocate.type = "button";
        allocate.append(icon("bi-plus-lg"), " Allocate table");
        allocate.addEventListener("click", () => openAllocation(mounted, null));
        box.append(allocate);
        body.replaceChildren(box);
      } else {
        body.replaceChildren(el("div", "small text-muted", data.message || "This applicant can't be given a table."));
      }

      historyWrap.replaceChildren();
      if (data.history.length) {
        const toggle = el("button", "btn btn-link btn-sm p-0", `Past tables (${data.history.length})`);
        toggle.type = "button";
        toggle.setAttribute("aria-expanded", "false");
        const list = el("ul", "list-unstyled small mt-2 mb-0 d-none");
        list.append(...data.history.map((h) => {
          const item = el("li", "border-start border-2 ps-2 mb-2");
          item.append(el("div", "fw-semibold", `${h.center.name} · Table ${h.table_number}`));
          item.append(el("div", "text-muted",
            `${formatDate(h.assigned_at)} – ${formatDate(h.released_at)}${h.released_by ? ` · released by ${h.released_by}` : ""}`));
          if (h.release_reason) item.append(el("div", "fst-italic", h.release_reason));
          if (h.released_items.length) item.append(el("div", "text-muted", `Returned: ${h.released_items.join("; ")}`));
          return item;
        }));
        toggle.addEventListener("click", () => {
          const open = list.classList.toggle("d-none") === false;
          toggle.setAttribute("aria-expanded", String(open));
        });
        historyWrap.append(toggle, list);
      }
    }

    async function load() {
      const result = await Api.request(`/inventory/allocations/?teacher=${opts.teacherId}`, { auth: true });
      if (result.status === 401) return mounted.expired();
      if (!result.ok) {
        body.replaceChildren();
        Api.showAlert(alertBox, "danger", `Could not load the table allocation. ${messages(result.data, result.status)}`);
        return;
      }
      data = result.data;
      render();
    }

    load();
    return { reload: load };
  }

  window.TableAllocation = { mount };
})();
