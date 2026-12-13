/**
 * Bootstrap modals instead of alert bars and browser dialogs
 * (markup: templates/base/modals.html).
 *
 * - Django messages pop up in #messageModal when the page loads.
 * - window.appConfirm(text, options) -> Promise<boolean>
 * - window.appAlert(text, options)   -> Promise<void>
 * - Any button or form with data-confirm="Question?" asks first
 *   (optional data-confirm-title, data-confirm-ok, data-confirm-variant).
 */
(function () {
  "use strict";

  const LEVELS = {
    // tag: [title, icon, header classes, severity]
    danger: ["Error", "bi-x-circle-fill", "bg-danger text-white", 4],
    warning: ["Warning", "bi-exclamation-triangle-fill", "bg-warning", 3],
    info: ["Notice", "bi-info-circle-fill", "bg-primary text-white", 2],
    success: ["Success", "bi-check-circle-fill", "bg-success text-white", 1],
  };
  const ICON_COLOR = { danger: "text-danger", warning: "text-warning", info: "text-primary", success: "text-success" };

  function levelOf(tags) {
    const tag = (tags || "").split(/\s+/).find((t) => LEVELS[t]);
    return tag || "info";
  }

  // ---------- Django messages ----------

  function showMessages() {
    const modalEl = document.getElementById("messageModal");
    if (!modalEl || !window.bootstrap) return;

    let worst = "success";
    modalEl.querySelectorAll("[data-message-level]").forEach((row) => {
      const level = levelOf(row.dataset.messageLevel);
      row.querySelector(".message-icon").classList.add(LEVELS[level][1], ICON_COLOR[level]);
      if (LEVELS[level][3] > LEVELS[worst][3]) worst = level;
    });

    const [title, icon, headerClass] = LEVELS[worst];
    modalEl.querySelector("[data-message-title]").textContent = title;
    modalEl.querySelector("[data-message-icon]").classList.add(icon);
    const header = modalEl.querySelector("[data-message-header]");
    header.classList.add(...headerClass.split(" "));
    if (headerClass.includes("text-white")) header.querySelector(".btn-close").classList.add("btn-close-white");

    const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
    const previousFocus = document.activeElement;
    modalEl.addEventListener("shown.bs.modal", () => modalEl.querySelector("[data-message-ok]").focus(), { once: true });
    modalEl.addEventListener(
      "hidden.bs.modal",
      () => {
        // Give focus back to the field the page wanted focused (e.g. POS search).
        const target = document.querySelector("[autofocus]") || previousFocus;
        if (target && target.focus) target.focus();
      },
      { once: true }
    );
    modal.show();

    // Success-only messages close by themselves after a moment.
    if (worst === "success") setTimeout(() => modal.hide(), 3000);
  }

  // ---------- confirm / alert dialogs ----------

  const dialogEl = document.getElementById("appDialog");

  function openDialog(text, { title, ok, cancel, variant, icon, focusCancel }) {
    if (!dialogEl || !window.bootstrap) {
      // No modal markup on this page: fall back to the browser dialog.
      return Promise.resolve(cancel === false ? (window.alert(text), true) : window.confirm(text));
    }
    return new Promise((resolve) => {
      const okButton = dialogEl.querySelector("[data-dialog-ok]");
      const cancelButton = dialogEl.querySelector("[data-dialog-cancel]");
      dialogEl.querySelector("[data-dialog-title]").textContent = title;
      dialogEl.querySelector("[data-dialog-body]").textContent = text;
      dialogEl.querySelector("[data-dialog-icon]").className = `bi me-2 ${icon}`;
      okButton.textContent = ok;
      okButton.className = `btn btn-${variant} px-4`;
      cancelButton.classList.toggle("d-none", cancel === false);
      if (cancel) cancelButton.textContent = cancel;

      const modal = bootstrap.Modal.getOrCreateInstance(dialogEl);
      const previousFocus = document.activeElement;
      let answer = false;

      const onOk = () => {
        answer = true;
        modal.hide();
      };
      okButton.addEventListener("click", onOk);
      // focusCancel: a stray Enter (e.g. the next barcode scan) must not say yes.
      dialogEl.addEventListener("shown.bs.modal", () => (focusCancel ? cancelButton : okButton).focus(), { once: true });
      dialogEl.addEventListener(
        "hidden.bs.modal",
        () => {
          okButton.removeEventListener("click", onOk);
          if (previousFocus && previousFocus.focus) previousFocus.focus();
          resolve(answer);
        },
        { once: true }
      );
      modal.show();
    });
  }

  window.appConfirm = function (text, options = {}) {
    const variant = options.variant || "primary";
    return openDialog(text, {
      title: options.title || "Please confirm",
      ok: options.ok || "Yes, continue",
      cancel: options.cancel || "Cancel",
      variant,
      focusCancel: !!options.focusCancel,
      icon:
        options.icon ||
        (variant === "danger" ? "bi-exclamation-octagon text-danger" : "bi-question-circle text-primary"),
    });
  };

  window.appAlert = function (text, options = {}) {
    const level = options.level || "warning";
    return openDialog(text, {
      title: options.title || LEVELS[level][0],
      ok: options.ok || "OK",
      cancel: false,
      variant: "primary",
      icon: `${LEVELS[level][1]} ${ICON_COLOR[level]}`,
    }).then(() => undefined);
  };

  // ---------- data-confirm on buttons and forms ----------

  function confirmOptions(el) {
    return {
      title: el.dataset.confirmTitle,
      ok: el.dataset.confirmOk,
      variant: el.dataset.confirmVariant,
    };
  }

  // A submit button with data-confirm (keeps its formaction / name when re-submitted).
  document.addEventListener("click", (e) => {
    const button = e.target.closest("button[data-confirm], input[type=submit][data-confirm], a[data-confirm]");
    if (!button) return;
    e.preventDefault();
    window.appConfirm(button.dataset.confirm, confirmOptions(button)).then((yes) => {
      if (!yes) return;
      if (button.tagName === "A") {
        window.location.href = button.href;
      } else if (button.form) {
        // requestSubmit fires no click, so this doesn't ask again; it keeps
        // the button's formaction/name like a normal click would.
        button.form.requestSubmit(button);
      }
    });
  });

  // A whole form with data-confirm.
  document.addEventListener("submit", (e) => {
    const form = e.target;
    if (!form.matches("form[data-confirm]")) return;
    if (form.dataset.confirmed === "1") {
      delete form.dataset.confirmed;
      return;
    }
    e.preventDefault();
    const submitter = e.submitter;
    window.appConfirm(form.dataset.confirm, confirmOptions(form)).then((yes) => {
      if (!yes) return;
      form.dataset.confirmed = "1";
      form.requestSubmit(submitter || undefined);
    });
  });

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", showMessages);
  else showMessages();
})();
