/**
 * Required documents checklist (Resume, 2x2 Picture, COG/Diploma/TOR, Valid ID):
 * upload, view, download and delete. Used on the staff Applicant Progress page
 * (/api/onboarding/applicants/<id>/documents/) and on My Profile for applicants
 * (/api/onboarding/me/documents/). Load after api.js and bootstrap.
 *
 *   DocumentsUI.mount(container, { basePath, onChange, onExpired, hiringStepName })
 *
 * The API enforces every rule (file type and size, who can edit, locked after hire).
 */
(function () {
  "use strict";

  const ACCEPT = ".pdf,.jpg,.jpeg,.png,.webp,application/pdf,image/jpeg,image/png,image/webp";
  const ALLOWED_EXT = /\.(pdf|jpe?g|png|webp)$/i;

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

  function formatSize(bytes) {
    if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
    return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  }

  function formatDate(value) {
    return value ? new Date(value).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "";
  }

  // ------------------------------------------------------------ preview modal (one per page)

  let previewUrl = null;

  function previewModal() {
    let modal = document.getElementById("documentPreviewModal");
    if (modal) return modal;
    modal = el("div", "modal fade");
    modal.id = "documentPreviewModal";
    modal.tabIndex = -1;
    modal.setAttribute("aria-labelledby", "documentPreviewTitle");
    modal.setAttribute("aria-hidden", "true");
    modal.innerHTML = `
      <div class="modal-dialog modal-xl modal-dialog-centered modal-dialog-scrollable">
        <div class="modal-content">
          <div class="modal-header">
            <h5 class="modal-title text-truncate" id="documentPreviewTitle">Document</h5>
            <button type="button" class="btn-close" data-bs-dismiss="modal" aria-label="Close"></button>
          </div>
          <div class="modal-body document-preview-body p-2" id="documentPreviewBody"></div>
          <div class="modal-footer">
            <button type="button" class="btn btn-outline-primary" id="documentPreviewDownload">
              <i class="bi bi-download" aria-hidden="true"></i> Download
            </button>
            <button type="button" class="btn btn-outline-secondary" data-bs-dismiss="modal">Close</button>
          </div>
        </div>
      </div>`;
    document.body.append(modal);
    // Opened from inside an offcanvas (Hired Teachers profile panel): pause the
    // panel's focus trap so focus and Esc stay with the preview, then restore it.
    // _focustrap is internal to the vendored Bootstrap 5.3.3.
    const pausedTraps = [];
    modal.addEventListener("show.bs.modal", () => {
      document.querySelectorAll(".offcanvas.show").forEach((panel) => {
        const instance = bootstrap.Offcanvas.getInstance(panel);
        if (instance && instance._focustrap) {
          instance._focustrap.deactivate();
          pausedTraps.push(instance._focustrap);
        }
      });
    });
    modal.addEventListener("hidden.bs.modal", () => {
      pausedTraps.splice(0).forEach((trap) => trap.activate());
    });
    modal.addEventListener("hidden.bs.modal", () => {
      document.getElementById("documentPreviewBody").replaceChildren();
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      previewUrl = null;
    });
    return modal;
  }

  async function openPreview(fileUrl, doc, onExpired) {
    const modal = previewModal();
    const body = document.getElementById("documentPreviewBody");
    document.getElementById("documentPreviewTitle").textContent = doc.original_name;
    body.replaceChildren(el("div", "text-center py-5 text-muted small", "Loading..."));
    document.getElementById("documentPreviewDownload").onclick = () => Api.download(`${fileUrl}?download=1`, doc.original_name);
    bootstrap.Modal.getOrCreateInstance(modal).show();

    const result = await Api.fetchBlob(fileUrl);
    if (result.status === 401 && onExpired) return onExpired();
    if (!result.ok) {
      body.replaceChildren(el("div", "alert alert-danger m-2", `Could not open the file (HTTP ${result.status}).`));
      return;
    }
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = URL.createObjectURL(result.blob);
    if (doc.content_type === "application/pdf") {
      const frame = el("iframe", "document-preview-frame");
      frame.title = doc.original_name;
      frame.src = previewUrl;
      body.replaceChildren(frame);
    } else {
      const img = el("img", "document-preview-image");
      img.alt = doc.original_name;
      img.src = previewUrl;
      body.replaceChildren(img);
    }
  }

  // ------------------------------------------------------------ checklist

  function mount(container, options) {
    const { basePath, onChange, onExpired } = options;
    const hiringStep = options.hiringStepName || "Launching / Hired";
    let state = null;

    const alertBox = el("div", "alert d-none");
    alertBox.setAttribute("role", "alert");
    alertBox.setAttribute("aria-live", "polite");
    const summary = el("div", "mb-3");
    const list = el("ul", "list-group documents-list");
    container.replaceChildren(alertBox, summary, list);

    function expired() {
      if (onExpired) onExpired();
    }

    function renderSummary() {
      const done = state.requirements.length - state.missing.length;
      const head = el("div", "d-flex flex-wrap align-items-center gap-2 mb-2");
      head.append(
        el("span", `badge ${state.complete ? "bg-success" : "bg-warning text-dark"}`,
          state.complete ? "Complete" : `${state.missing.length} missing`),
        el("span", "small text-muted", `${done} of ${state.requirements.length} submitted`)
      );
      const bar = el("div", "progress");
      bar.style.height = "6px";
      const fill = el("div", `progress-bar ${state.complete ? "bg-success" : "bg-warning"}`);
      fill.style.width = `${Math.round((done / state.requirements.length) * 100)}%`;
      bar.setAttribute("role", "progressbar");
      bar.setAttribute("aria-valuenow", String(done));
      bar.setAttribute("aria-valuemin", "0");
      bar.setAttribute("aria-valuemax", String(state.requirements.length));
      bar.setAttribute("aria-label", "Documents submitted");
      bar.append(fill);

      const note = el("p", "small text-muted mb-0 mt-2");
      if (state.locked) {
        note.textContent = "Documents are locked because onboarding is closed (hired or withdrawn). An admin must reopen it to make changes.";
      } else {
        note.textContent = `All four are required before "${hiringStep}". PDF, JPG, PNG or WEBP, up to ${state.max_upload_mb} MB each.`;
      }
      summary.replaceChildren(head, bar, note);
    }

    function fileRow(requirement, doc) {
      const fileUrl = `${basePath}${doc.id}/`;
      const row = el("li", "d-flex flex-wrap align-items-center gap-2 py-1");
      const isPdf = doc.content_type === "application/pdf";
      row.append(icon(isPdf ? "bi-file-earmark-pdf text-danger" : "bi-file-earmark-image text-primary"));

      const name = el("button", "btn btn-link btn-sm p-0 text-start text-truncate document-name", doc.original_name);
      name.type = "button";
      name.title = `View ${doc.original_name}`;
      name.addEventListener("click", () => openPreview(fileUrl, doc, expired));
      const meta = el("span", "small text-muted",
        `${formatSize(doc.size)} · ${formatDate(doc.uploaded_at)}${doc.uploaded_by ? ` · by ${doc.uploaded_by}` : ""}`);
      const info = el("div", "d-flex flex-column flex-grow-1 min-w-0");
      info.append(name, meta);
      row.append(info);

      const actions = el("div", "d-flex gap-1 ms-auto");
      const download = el("button", "btn btn-outline-secondary btn-sm");
      download.type = "button";
      download.title = "Download";
      download.setAttribute("aria-label", `Download ${doc.original_name}`);
      download.append(icon("bi-download"));
      download.addEventListener("click", async () => {
        const result = await Api.download(`${fileUrl}?download=1`, doc.original_name);
        if (result.status === 401) expired();
        else if (!result.ok) Api.showAlert(alertBox, "danger", `Could not download the file (HTTP ${result.status}).`);
      });
      actions.append(download);

      if (state.can_edit) {
        const remove = el("button", "btn btn-outline-danger btn-sm");
        remove.type = "button";
        remove.title = "Delete";
        remove.setAttribute("aria-label", `Delete ${doc.original_name}`);
        remove.append(icon("bi-trash"));
        remove.addEventListener("click", async () => {
          if (!window.confirm(`Delete "${doc.original_name}" from ${requirement.label}?`)) return;
          Api.hideAlert(alertBox);
          const restore = Api.busy(remove, "");
          const result = await Api.request(fileUrl, { method: "DELETE", auth: true });
          restore();
          if (result.status === 401) return expired();
          if (!result.ok) {
            Api.showAlert(alertBox, "danger", result.data.detail || `Could not delete the file (HTTP ${result.status}).`);
            return;
          }
          Api.showAlert(alertBox, "success", `Deleted ${doc.original_name}.`);
          await load();
          if (onChange) onChange(state);
        });
        actions.append(remove);
      }
      row.append(actions);
      return row;
    }

    function uploadButton(requirement) {
      const input = el("input", "d-none");
      input.type = "file";
      input.accept = ACCEPT;
      input.setAttribute("aria-label", `Upload ${requirement.label}`);
      const button = el("button", "btn btn-outline-primary btn-sm");
      button.type = "button";
      button.append(icon("bi-upload"), document.createTextNode(requirement.files.length ? " Add file" : " Upload"));
      button.addEventListener("click", () => input.click());

      input.addEventListener("change", async () => {
        const file = input.files[0];
        input.value = "";
        if (!file) return;
        Api.hideAlert(alertBox);
        if (!ALLOWED_EXT.test(file.name)) {
          Api.showAlert(alertBox, "warning", `${file.name}: upload a PDF, JPG, PNG or WEBP file.`);
          return;
        }
        if (file.size > state.max_upload_mb * 1024 * 1024) {
          Api.showAlert(alertBox, "warning", `${file.name} is larger than ${state.max_upload_mb} MB.`);
          return;
        }
        const body = new FormData();
        body.append("doc_type", requirement.doc_type);
        body.append("file", file);
        const restore = Api.busy(button, "Uploading...");
        const result = await Api.request(basePath, { method: "POST", auth: true, body });
        restore();
        if (result.status === 401) return expired();
        if (!result.ok) {
          const errors = result.data || {};
          const message = [].concat(errors.file || [], errors.doc_type || [], errors.detail || []).join(" ");
          Api.showAlert(alertBox, "danger", message || `Upload failed (HTTP ${result.status}).`);
          return;
        }
        Api.showAlert(alertBox, "success", `Uploaded ${file.name} as ${requirement.label}.`);
        state = result.data;
        render();
        if (onChange) onChange(state);
      });

      const wrap = el("div");
      wrap.append(button, input);
      return wrap;
    }

    function render() {
      renderSummary();
      list.replaceChildren(...state.requirements.map((requirement) => {
        const item = el("li", "list-group-item py-3");
        const top = el("div", "d-flex flex-wrap align-items-start gap-2");
        const done = requirement.files.length > 0;
        const mark = icon(done ? "bi-check-circle-fill text-success fs-5" : "bi-circle text-secondary fs-5");
        const title = el("div", "flex-grow-1 min-w-0 document-title");
        const name = el("div", "fw-semibold", requirement.label);
        if (!done) name.append(" ", el("span", "badge bg-light text-danger border ms-1", "Required"));
        title.append(name, el("div", "small text-muted", requirement.hint));
        top.append(mark, title);
        if (state.can_edit && requirement.files.length < state.max_files_per_type) top.append(uploadButton(requirement));
        item.append(top);
        if (requirement.files.length) {
          const files = el("ul", "list-unstyled mb-0 mt-2 ps-4 ms-2");
          files.append(...requirement.files.map((doc) => fileRow(requirement, doc)));
          item.append(files);
        }
        return item;
      }));
    }

    async function load() {
      const result = await Api.request(basePath, { auth: true });
      if (result.status === 401) return expired();
      if (!result.ok) {
        summary.replaceChildren();
        list.replaceChildren();
        Api.showAlert(alertBox, "danger", `Could not load documents. ${result.data.detail || `HTTP ${result.status}`}`);
        return;
      }
      state = result.data;
      render();
    }

    load();
    return { reload: load, get state() { return state; } };
  }

  window.DocumentsUI = { mount };
})();
