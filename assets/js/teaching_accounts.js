/**
 * Teaching profile of a hired teacher: their accounts on third-party ESL
 * platforms (teacher name, ESL type, username, password, account status,
 * launch date), status updates / concerns, and the change history.
 * Also the "ESL Types & Statuses" lists, which HR and admins extend.
 *
 * Used by the teacher panel on Hired Teachers (teachers.js):
 *   TeachingAccounts.mount(container, { applicantId, addButton, onExpired, onChange })
 *   TeachingAccounts.options()  -> { esl_type: [...], account_status: [...] }
 *
 * Usernames and passwords are shown as plain text on purpose (staff compare
 * them with the platform). The API only sends them to staff.
 */
(function () {
  "use strict";

  const { el, formatDate, formatDateTime } = OnboardingUI;
  const current = Api.session.get();
  const role = current && current.user && current.user.role;
  const canEditLists = role === "hr" || role === "admin";

  function icon(name) {
    const i = el("i", `bi ${name}`);
    i.setAttribute("aria-hidden", "true");
    return i;
  }

  function day(value) {
    return value ? formatDate(`${value}T00:00:00`) : "";
  }

  // Modals opened above the teacher panel (an offcanvas): pause the panel's
  // focus trap so typing and Esc go to the modal. Internal to Bootstrap 5.3.3.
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

  // ------------------------------------------------------------ options (ESL types, statuses)

  let optionsCache = null;
  const optionListeners = [];

  async function loadOptions(force) {
    if (optionsCache && !force) return optionsCache;
    const { ok, data } = await Api.request("/onboarding/teaching-options/", { auth: true });
    optionsCache = { esl_type: [], account_status: [], shift: [] };
    if (ok) data.forEach((option) => optionsCache[option.kind].push(option));
    optionListeners.forEach((listener) => listener(optionsCache));
    return optionsCache;
  }

  function fillSelect(select, kind, selectedId) {
    const keep = selectedId !== undefined ? String(selectedId || "") : select.value;
    select.replaceChildren(new Option("Choose...", ""));
    (optionsCache[kind] || []).forEach((option) => {
      // Inactive ones only appear when already selected (kept on existing accounts).
      if (!option.is_active && String(option.id) !== keep) return;
      select.append(new Option(option.is_active ? option.name : `${option.name} (not in use)`, String(option.id)));
    });
    select.value = keep;
  }

  async function addOption(kind, name) {
    return Api.request("/onboarding/teaching-options/", { method: "POST", auth: true, body: { kind, name } });
  }

  /** The + button beside a select opens a small inline "add" field below it. */
  function wireInlineAdd(form, alertBox) {
    form.querySelectorAll("[data-add-option]").forEach((button) => {
      const kind = button.dataset.addOption;
      const label = kind === "esl_type" ? "ESL type" : "account status";
      const group = button.closest(".input-group");
      const select = group.querySelector("select");
      const row = el("div", "input-group input-group-sm mt-2 d-none");
      const input = el("input", "form-control");
      input.type = "text";
      input.maxLength = 60;
      input.placeholder = `New ${label}`;
      input.setAttribute("aria-label", `New ${label}`);
      const save = el("button", "btn btn-primary", "Add");
      save.type = "button";
      const cancel = el("button", "btn btn-outline-secondary", "Cancel");
      cancel.type = "button";
      row.append(input, save, cancel);
      // After the select's feedback element, so errors stay right under the select.
      const feedback = group.parentElement.querySelector(`[data-error-for="${select.name}"]`);
      (feedback || group).after(row);

      const close = () => {
        row.classList.add("d-none");
        input.value = "";
      };
      button.addEventListener("click", () => {
        row.classList.toggle("d-none");
        if (!row.classList.contains("d-none")) input.focus();
      });
      cancel.addEventListener("click", close);
      const submit = async () => {
        const name = input.value.trim();
        if (!name) return input.focus();
        const restore = Api.busy(save, "");
        const result = await addOption(kind, name);
        restore();
        if (!result.ok) {
          const message = [].concat(result.data.name || [], result.data.detail || []).join(" ");
          Api.showAlert(alertBox, "danger", message || `Could not add (HTTP ${result.status}).`);
          return;
        }
        Api.hideAlert(alertBox);
        await loadOptions(true);
        form.querySelectorAll(`select[name="${select.name}"]`).forEach((s) => fillSelect(s, kind));
        fillSelect(select, kind, result.data.id);
        close();
      };
      save.addEventListener("click", submit);
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          submit();
        }
      });
      form.addEventListener("reset", close);
    });
  }

  // ------------------------------------------------------------ account / status modals (one set per page)

  const accountModalEl = document.getElementById("teachingAccountModal");
  const accountForm = document.getElementById("teachingAccountForm");
  const accountAlert = document.getElementById("teachingAccountAlert");
  const statusModalEl = document.getElementById("teachingStatusModal");
  const statusForm = document.getElementById("teachingStatusForm");
  const statusAlert = document.getElementById("teachingStatusAlert");
  let active = null; // { mounted, account }

  if (accountModalEl) {
    pauseOffcanvasWhileOpen(accountModalEl);
    pauseOffcanvasWhileOpen(statusModalEl);
    wireInlineAdd(accountForm, accountAlert);
    wireInlineAdd(statusForm, statusAlert);
    Api.clearErrorsOnEdit(accountForm);
    Api.clearErrorsOnEdit(statusForm);
  }

  async function openAccountModal(mounted, account) {
    active = { mounted, account };
    accountForm.reset();
    Api.hideAlert(accountAlert);
    Api.clearFieldErrors(accountForm);
    await loadOptions();
    const f = accountForm.elements;
    document.getElementById("teachingAccountTitle").textContent = account
      ? `Edit ${account.esl_type.name} account`
      : "Add teaching account";
    f.teacher_name.value = account ? account.teacher_name : mounted.defaultTeacherName || "";
    f.username.value = account ? account.username : "";
    f.password.value = account ? account.password : "";
    f.launched_on.value = account && account.launched_on ? account.launched_on : "";
    f.launched_on.max = OnboardingUI.toDateInput(new Date());
    const defaultEsl = optionsCache.esl_type.find((o) => o.is_active);
    const defaultStatus = optionsCache.account_status.find((o) => o.is_active && o.name === "Active") ||
      optionsCache.account_status.find((o) => o.is_active);
    fillSelect(f.esl_type, "esl_type", account ? account.esl_type.id : defaultEsl && defaultEsl.id);
    fillSelect(f.status, "account_status", account ? account.status.id : defaultStatus && defaultStatus.id);
    bootstrap.Modal.getOrCreateInstance(accountModalEl).show();
  }

  async function openStatusModal(mounted, account) {
    active = { mounted, account };
    statusForm.reset();
    Api.hideAlert(statusAlert);
    Api.clearFieldErrors(statusForm);
    await loadOptions();
    document.getElementById("teachingStatusTitle").textContent =
      `Status / concern: ${account.esl_type.name} · ${account.username}`;
    fillSelect(statusForm.elements.status, "account_status", account.status.id);
    bootstrap.Modal.getOrCreateInstance(statusModalEl).show();
  }

  async function submitAccount(event) {
    event.preventDefault();
    if (!active) return;
    Api.hideAlert(accountAlert);
    Api.clearFieldErrors(accountForm);
    const f = accountForm.elements;
    const body = {
      teacher_name: f.teacher_name.value.trim(),
      esl_type: f.esl_type.value ? Number(f.esl_type.value) : null,
      username: f.username.value.trim(),
      password: f.password.value,
      status: f.status.value ? Number(f.status.value) : null,
      launched_on: f.launched_on.value || null,
      note: f.note.value.trim(),
    };
    const errors = {};
    if (!body.teacher_name) errors.teacher_name = ["Enter the teacher name."];
    if (!body.esl_type) errors.esl_type = ["Choose the ESL type."];
    if (!body.username) errors.username = ["Enter the username."];
    if (!body.status) errors.status = ["Choose the account status."];
    if (Object.keys(errors).length) {
      Api.showFieldErrors(accountForm, errors);
      return;
    }
    const { mounted, account } = active;
    const base = `/onboarding/applicants/${mounted.applicantId}/teaching-accounts/`;
    const restore = Api.busy(document.getElementById("teachingAccountSubmit"), "Saving...");
    const result = await Api.request(account ? `${base}${account.id}/` : base, {
      method: account ? "PATCH" : "POST",
      auth: true,
      body,
    });
    restore();
    if (result.status === 401) return mounted.expired();
    if (result.ok) {
      bootstrap.Modal.getOrCreateInstance(accountModalEl).hide();
      mounted.apply(result.data, account ? "Teaching account updated." : "Teaching account added.");
      return;
    }
    const unmatched = result.status === 400 ? Api.showFieldErrors(accountForm, result.data) : [result.data.detail || `HTTP ${result.status}`];
    if (unmatched.length) Api.showAlert(accountAlert, "danger", unmatched.join(" "));
  }

  async function submitStatus(event) {
    event.preventDefault();
    if (!active) return;
    Api.hideAlert(statusAlert);
    Api.clearFieldErrors(statusForm);
    const { mounted, account } = active;
    const status = Number(statusForm.elements.status.value);
    const note = statusForm.elements.note.value.trim();
    if (!status) {
      Api.showFieldErrors(statusForm, { status: ["Choose the account status."] });
      return;
    }
    if (status === account.status.id && !note) {
      Api.showFieldErrors(statusForm, { note: ["Change the status or write the concern."] });
      return;
    }
    const restore = Api.busy(document.getElementById("teachingStatusSubmit"), "Saving...");
    const result = await Api.request(`/onboarding/applicants/${mounted.applicantId}/teaching-accounts/${account.id}/`, {
      method: "PATCH",
      auth: true,
      body: { status, note },
    });
    restore();
    if (result.status === 401) return mounted.expired();
    if (result.ok) {
      bootstrap.Modal.getOrCreateInstance(statusModalEl).hide();
      mounted.apply(result.data, "Status / concern saved.");
      return;
    }
    const unmatched = result.status === 400 ? Api.showFieldErrors(statusForm, result.data) : [result.data.detail || `HTTP ${result.status}`];
    if (unmatched.length) Api.showAlert(statusAlert, "danger", unmatched.join(" "));
  }

  if (accountForm) {
    accountForm.addEventListener("submit", submitAccount);
    statusForm.addEventListener("submit", submitStatus);
  }

  // ------------------------------------------------------------ the profile section

  function copyButton(value, label) {
    const button = el("button", "btn btn-link btn-sm p-0 ms-2 text-muted");
    button.type = "button";
    button.title = `Copy ${label}`;
    button.setAttribute("aria-label", `Copy ${label}`);
    button.append(icon("bi-clipboard"));
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(value);
        button.replaceChildren(icon("bi-clipboard-check text-success"));
      } catch (err) {
        // Clipboard needs HTTPS or localhost; on a LAN address, select the text instead.
        const range = document.createRange();
        range.selectNodeContents(button.previousElementSibling);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        button.title = "Selected: press Ctrl+C to copy";
      }
      setTimeout(() => button.replaceChildren(icon("bi-clipboard")), 1500);
    });
    return button;
  }

  function credential(label, value) {
    const row = el("div", "d-flex align-items-center small mb-1");
    row.append(el("span", "text-muted credential-label", label));
    if (value) {
      row.append(el("code", "credential-value", value), copyButton(value, label.toLowerCase()));
    } else {
      row.append(el("span", "text-muted", "—"));
    }
    return row;
  }

  function historyItem(row) {
    const item = el("li", "border-start border-2 ps-2 mb-2");
    const head = el("div");
    head.append(el("strong", "", row.action_label), el("span", "text-muted", ` · ${row.account}`));
    item.append(head);
    Object.entries(row.changes || {}).forEach(([field, [from, to]]) => {
      const line = el("div", "text-break");
      line.append(`${field}: `);
      if (row.action !== "created") line.append(el("span", "text-decoration-line-through text-muted", from || "(empty)"), " → ");
      line.append(el("span", "fw-semibold", to || "(empty)"));
      item.append(line);
    });
    if (row.note) item.append(el("div", "fst-italic", row.note));
    item.append(el("div", "text-muted", `${row.changed_by || "Someone"} · ${formatDateTime(row.changed_at)}`));
    return item;
  }

  function mount(container, options) {
    const { applicantId, addButton, onExpired, onChange } = options;
    let data = null;
    const mounted = {
      applicantId,
      defaultTeacherName: options.defaultTeacherName || "",
      expired: () => onExpired && onExpired(),
      apply(result, message) {
        data = result;
        render();
        if (message) Api.showAlert(alertBox, "success", message);
        if (onChange) onChange(data);
      },
    };

    const alertBox = el("div", "alert d-none");
    alertBox.setAttribute("role", "alert");
    const list = el("div");
    const historyWrap = el("div", "mt-2");
    container.replaceChildren(alertBox, list, historyWrap);

    if (addButton) {
      const fresh = addButton.cloneNode(true); // drop listeners from the previous teacher
      addButton.replaceWith(fresh);
      fresh.addEventListener("click", () => openAccountModal(mounted, null));
      mounted.addButton = fresh;
    }

    function render() {
      if (mounted.addButton) mounted.addButton.classList.toggle("d-none", !(data.can_edit && data.hired));
      if (!data.accounts.length) {
        list.replaceChildren(el("p", "small text-muted mb-0", data.can_edit && data.hired
          ? "No teaching account yet. Add the platform account this teacher was launched on."
          : "No teaching account recorded."));
      } else {
        list.replaceChildren(...data.accounts.map((account) => {
          const card = el("div", "border rounded p-3 mb-2 teaching-account");
          const top = el("div", "d-flex flex-wrap align-items-start gap-2");
          const title = el("div", "flex-grow-1 min-w-0");
          const name = el("div", "fw-semibold");
          name.append(el("span", "badge bg-primary me-2", account.esl_type.name), account.teacher_name);
          title.append(name);
          const meta = [];
          if (account.launched_on) meta.push(`Launched ${day(account.launched_on)}`);
          if (account.updated_by) meta.push(`Updated by ${account.updated_by}, ${formatDateTime(account.updated_at)}`);
          if (meta.length) title.append(el("div", "small text-muted", meta.join(" · ")));
          const statusBadge = el("span", `badge ${account.status.name.toLowerCase() === "active" ? "bg-success" : "bg-warning text-dark"}`,
            account.status.name);
          top.append(title, statusBadge);
          card.append(top);

          const creds = el("div", "mt-2");
          creds.append(credential("Username", account.username), credential("Password", account.password));
          card.append(creds);

          const lastNote = data.history.find((h) => h.account_id === account.id && h.note);
          if (lastNote) {
            const note = el("div", "small mt-2 p-2 bg-light rounded");
            note.append(el("span", "text-muted", `Latest concern (${formatDate(lastNote.changed_at)}): `), lastNote.note);
            card.append(note);
          }

          if (data.can_edit) {
            const actions = el("div", "d-flex flex-wrap gap-2 mt-2");
            const edit = el("button", "btn btn-outline-primary btn-sm");
            edit.type = "button";
            edit.append(icon("bi-pencil"), " Edit");
            edit.addEventListener("click", () => openAccountModal(mounted, account));
            const concern = el("button", "btn btn-outline-secondary btn-sm");
            concern.type = "button";
            concern.append(icon("bi-chat-left-text"), " Status / concern");
            concern.addEventListener("click", () => openStatusModal(mounted, account));
            const remove = el("button", "btn btn-outline-danger btn-sm ms-auto");
            remove.type = "button";
            remove.setAttribute("aria-label", `Delete ${account.esl_type.name} account ${account.username}`);
            remove.append(icon("bi-trash"));
            remove.addEventListener("click", async () => {
              if (!window.confirm(`Delete the ${account.esl_type.name} account "${account.username}"? The history is kept.`)) return;
              const result = await Api.request(
                `/onboarding/applicants/${applicantId}/teaching-accounts/${account.id}/`, { method: "DELETE", auth: true }
              );
              if (result.status === 401) return mounted.expired();
              if (!result.ok) {
                Api.showAlert(alertBox, "danger", result.data.detail || `Could not delete (HTTP ${result.status}).`);
                return;
              }
              await load();
              Api.showAlert(alertBox, "success", "Teaching account deleted.");
              if (onChange) onChange(data);
            });
            actions.append(edit, concern, remove);
            card.append(actions);
          }
          return card;
        }));
      }

      historyWrap.replaceChildren();
      if (data.history.length) {
        const toggle = el("button", "btn btn-link btn-sm p-0", `Account history (${data.history.length})`);
        toggle.type = "button";
        const items = el("ul", "list-unstyled small mt-2 mb-0 d-none");
        items.append(...data.history.map(historyItem));
        toggle.setAttribute("aria-expanded", "false");
        toggle.addEventListener("click", () => {
          const open = items.classList.toggle("d-none") === false;
          toggle.setAttribute("aria-expanded", String(open));
        });
        historyWrap.append(toggle, items);
      }
    }

    async function load() {
      const result = await Api.request(`/onboarding/applicants/${applicantId}/teaching-accounts/`, { auth: true });
      if (result.status === 401) return mounted.expired();
      if (!result.ok) {
        list.replaceChildren();
        Api.showAlert(alertBox, "danger", `Could not load teaching accounts. ${result.data.detail || `HTTP ${result.status}`}`);
        return;
      }
      data = result.data;
      render();
    }

    load();
    return { reload: load };
  }

  // ------------------------------------------------------------ manage lists modal

  const listsModalEl = document.getElementById("manageListsModal");
  const listsAlert = document.getElementById("manageListsAlert");

  function renderLists() {
    document.querySelectorAll("[data-option-list]").forEach((block) => {
      const kind = block.dataset.optionList;
      const ul = block.querySelector("ul");
      ul.replaceChildren(...optionsCache[kind].map((option) => {
        const li = el("li", "list-group-item d-flex align-items-center gap-2 py-2");
        const name = el("input", "form-control form-control-sm");
        name.value = option.name;
        name.maxLength = 60;
        name.setAttribute("aria-label", `Name of ${option.name}`);
        const switchWrap = el("div", "form-check form-switch mb-0");
        const toggle = el("input", "form-check-input");
        toggle.type = "checkbox";
        toggle.role = "switch";
        toggle.checked = option.is_active;
        toggle.title = option.is_active ? "In use" : "Not in use";
        toggle.setAttribute("aria-label", `${option.name} in use`);
        switchWrap.append(toggle);
        const used = el("span", "badge bg-light text-dark border", String(option.accounts || 0));
        used.title = "Accounts using it";
        const save = el("button", "btn btn-outline-primary btn-sm", "Save");
        save.type = "button";
        save.addEventListener("click", async () => {
          Api.hideAlert(listsAlert);
          const restore = Api.busy(save, "");
          const result = await Api.request(`/onboarding/teaching-options/${option.id}/`, {
            method: "PATCH", auth: true, body: { name: name.value.trim(), is_active: toggle.checked },
          });
          restore();
          if (!result.ok) {
            Api.showAlert(listsAlert, "danger", [].concat(result.data.name || [], result.data.detail || []).join(" ") || `HTTP ${result.status}`);
            return;
          }
          Api.showAlert(listsAlert, "success", `Saved "${result.data.name}".`);
          await loadOptions(true);
          renderLists();
        });
        if (!option.is_active) li.classList.add("bg-light");
        li.append(name, used, switchWrap, save);
        return li;
      }));
    });
  }

  if (listsModalEl) {
    document.querySelectorAll("[data-option-list]").forEach((block) => {
      const kind = block.dataset.optionList;
      const input = block.querySelector(".input-group input");
      const button = block.querySelector(".input-group button");
      const submit = async () => {
        const name = input.value.trim();
        if (!name) return input.focus();
        Api.hideAlert(listsAlert);
        const restore = Api.busy(button, "");
        const result = await addOption(kind, name);
        restore();
        if (!result.ok) {
          Api.showAlert(listsAlert, "danger", [].concat(result.data.name || [], result.data.detail || []).join(" ") || `HTTP ${result.status}`);
          return;
        }
        input.value = "";
        Api.showAlert(listsAlert, "success", `Added "${result.data.name}".`);
        await loadOptions(true);
        renderLists();
      };
      button.addEventListener("click", submit);
      input.addEventListener("keydown", (event) => {
        if (event.key === "Enter") {
          event.preventDefault();
          submit();
        }
      });
    });
    const openButton = document.getElementById("manageListsButton");
    if (openButton && canEditLists) {
      openButton.addEventListener("click", async () => {
        Api.hideAlert(listsAlert);
        await loadOptions(true);
        renderLists();
        bootstrap.Modal.getOrCreateInstance(listsModalEl).show();
      });
    }
  }

  window.TeachingAccounts = {
    mount,
    options: loadOptions,
    onOptionsChange: (listener) => optionListeners.push(listener),
  };
})();
