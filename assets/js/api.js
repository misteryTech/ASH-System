/**
 * Shared helpers for calling the Django REST API (backend/).
 * Load this before any page script that talks to the API.
 */
(function () {
  "use strict";

  // The API is served by the same Django server as the pages.
  const API_BASE_URL = "/api";

  const LOGIN_PAGE = "/login/";
  // Where each role lands after logging in.
  const HOME_BY_ROLE = {
    applicant: "/home/",
    hr: "/dashboard/",
    it_specialist: "/dashboard/",
    admin: "/dashboard/",
  };
  // Password change request statuses -> Bootstrap badge classes.
  const REQUEST_STATUS_BADGES = {
    pending: "bg-warning text-dark",
    approved: "bg-success",
    rejected: "bg-danger",
    cancelled: "bg-secondary",
    expired: "bg-secondary",
  };
  const ROLE_LABELS = {
    applicant: "Applicant",
    hr: "HR",
    it_specialist: "IT Specialist",
    admin: "Admin",
  };

  // ------------------------------------------------------------ session
  // "Remember me" keeps tokens in localStorage; otherwise sessionStorage,
  // which is cleared when the browser closes.

  const KEY = "cleveroaks.session";

  function readStore(store) {
    try {
      return JSON.parse(store.getItem(KEY)) || null;
    } catch (err) {
      return null;
    }
  }

  const session = {
    get() {
      return readStore(localStorage) || readStore(sessionStorage);
    },
    save({ access, refresh, user }, remember) {
      const current = session.get() || {};
      const next = {
        access: access || current.access,
        refresh: refresh || current.refresh,
        user: user || current.user,
        remember: remember === undefined ? Boolean(current.remember) : remember,
      };
      session.clear();
      (next.remember ? localStorage : sessionStorage).setItem(KEY, JSON.stringify(next));
    },
    clear() {
      localStorage.removeItem(KEY);
      sessionStorage.removeItem(KEY);
    },
  };

  // ------------------------------------------------------------ requests

  async function rawRequest(path, { method = "GET", body, token } = {}) {
    // FormData (file uploads) sets its own multipart Content-Type; everything else is JSON.
    const isForm = typeof FormData !== "undefined" && body instanceof FormData;
    const headers = { Accept: "application/json" };
    if (!isForm) headers["Content-Type"] = "application/json";
    if (token) headers.Authorization = `Bearer ${token}`;

    let response;
    try {
      response = await fetch(API_BASE_URL + path, {
        method,
        headers,
        body: body === undefined ? undefined : isForm ? body : JSON.stringify(body),
      });
    } catch (err) {
      return {
        ok: false,
        status: 0,
        data: { detail: `Cannot reach the server at ${API_BASE_URL}. Make sure the API is running.` },
      };
    }

    let data = {};
    try {
      data = await response.json();
    } catch (err) {
      // Empty or non-JSON body; keep data as {}.
    }
    return { ok: response.ok, status: response.status, data };
  }

  // One refresh at a time, shared by concurrent requests.
  let refreshing = null;

  function refreshAccessToken() {
    const current = session.get();
    if (!current || !current.refresh) return Promise.resolve(false);
    if (!refreshing) {
      refreshing = rawRequest("/auth/token/refresh/", {
        method: "POST",
        body: { refresh: current.refresh },
      })
        .then(({ ok, data }) => {
          if (!ok) return false;
          session.save({ access: data.access, refresh: data.refresh });
          return true;
        })
        .finally(() => (refreshing = null));
    }
    return refreshing;
  }

  /**
   * Send a JSON request. Never throws: network failures come back as
   * { ok: false, status: 0, data: { detail } } so callers handle one shape.
   * With auth: true, the access token is attached and refreshed once on 401.
   */
  async function request(path, { method = "GET", body, auth = false } = {}) {
    if (!auth) return rawRequest(path, { method, body });

    const current = session.get();
    let result = await rawRequest(path, { method, body, token: current && current.access });
    if (result.status === 401 && (await refreshAccessToken())) {
      result = await rawRequest(path, { method, body, token: session.get().access });
    }
    return result;
  }

  /**
   * Download a file from an authenticated endpoint (e.g. a CSV export).
   * A plain <a href> can't send the Authorization header, so fetch it and
   * hand the browser a blob. Returns { ok, status }.
   */
  async function download(path, fallbackName) {
    const result = await fetchBlob(path);
    if (!result.ok) return { ok: false, status: result.status };
    const url = URL.createObjectURL(result.blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = result.filename || fallbackName;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    return { ok: true, status: result.status };
  }

  /**
   * Fetch a file from an authenticated endpoint as a Blob (refreshing the
   * token once on 401). Returns { ok, status, blob, filename }.
   */
  async function fetchBlob(path) {
    const attempt = () => {
      const current = session.get();
      return fetch(API_BASE_URL + path, {
        headers: current && current.access ? { Authorization: `Bearer ${current.access}` } : {},
      });
    };
    let response;
    try {
      response = await attempt();
      if (response.status === 401 && (await refreshAccessToken())) response = await attempt();
    } catch (err) {
      return { ok: false, status: 0 };
    }
    if (!response.ok) return { ok: false, status: response.status };
    const disposition = response.headers.get("Content-Disposition") || "";
    const encoded = /filename\*=utf-8''([^;]+)/i.exec(disposition);
    const plain = /filename="([^"]+)"/.exec(disposition);
    let filename = plain ? plain[1] : null;
    if (encoded) {
      try {
        filename = decodeURIComponent(encoded[1]);
      } catch (err) {
        // keep the plain name
      }
    }
    return { ok: true, status: response.status, blob: await response.blob(), filename };
  }

  // ------------------------------------------------------------ navigation

  function homeFor(role) {
    return HOME_BY_ROLE[role] || "/dashboard/";
  }

  /** Go to the login page, optionally with a notice (?expired=1) and a page to return to (?next=). */
  function goToLogin(reason, next) {
    const params = new URLSearchParams();
    if (reason) params.set(reason, "1");
    if (next) params.set("next", next);
    const query = params.toString();
    window.location.replace(query ? `${LOGIN_PAGE}?${query}` : LOGIN_PAGE);
  }

  /** The ?next= page to return to after login, if it is a safe same-site path. */
  function nextPage() {
    const next = new URLSearchParams(window.location.search).get("next");
    return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith(LOGIN_PAGE) ? next : null;
  }

  /** Redirect to the login page unless a session exists. Returns the session. */
  function requireLogin() {
    const current = session.get();
    if (!current || !current.access) {
      goToLogin(null, window.location.pathname + window.location.search);
      return null;
    }
    return current;
  }

  async function logout() {
    const current = session.get();
    // Forget the tokens locally first, so the user is signed out in this
    // browser even if the request below is interrupted or fails.
    session.clear();
    if (current && current.refresh) {
      await rawRequest("/auth/logout/", {
        method: "POST",
        body: { refresh: current.refresh },
        token: current.access,
      });
    }
    goToLogin("logged_out");
  }

  // ------------------------------------------------------------ form errors

  // A field is one input, or several for a radio group (RadioNodeList).
  function inputsFor(form, name) {
    const field = form.elements[name];
    if (!field) return [];
    return field instanceof RadioNodeList ? Array.from(field) : [field];
  }

  function clearFieldError(form, name) {
    inputsFor(form, name).forEach((el) => el.classList.remove("is-invalid"));
    const feedback = form.querySelector(`[data-error-for="${name}"]`);
    if (feedback) {
      feedback.textContent = "";
      feedback.classList.remove("d-block");
    }
  }

  function clearFieldErrors(form) {
    form.querySelectorAll(".is-invalid").forEach((el) => el.classList.remove("is-invalid"));
    form.querySelectorAll("[data-error-for]").forEach((el) => {
      el.textContent = "";
      el.classList.remove("d-block");
    });
  }

  /**
   * Show DRF-style errors ({ field: ["message", ...] }) under matching inputs.
   * Returns messages that have no matching field (e.g. "detail") so the
   * caller can show them in a general alert.
   */
  function showFieldErrors(form, errors) {
    const unmatched = [];
    let first = null;

    Object.entries(errors || {}).forEach(([field, messages]) => {
      const text = [].concat(messages).join(" ");
      const inputs = inputsFor(form, field);
      const feedback = form.querySelector(`[data-error-for="${field}"]`);
      if (inputs.length && feedback) {
        inputs.forEach((el) => el.classList.add("is-invalid"));
        feedback.textContent = text;
        // Radio groups: the message isn't a direct sibling of an input, so show it explicitly.
        feedback.classList.add("d-block");
        first = first || inputs[0];
      } else {
        unmatched.push(text);
      }
    });

    if (first) first.focus();
    return unmatched;
  }

  /** Remove a field's error as soon as the user edits it. */
  function clearErrorsOnEdit(form) {
    ["input", "change"].forEach((type) =>
      form.addEventListener(type, (event) => {
        const input = event.target;
        if (input.name && input.classList && input.classList.contains("is-invalid")) {
          clearFieldError(form, input.name);
        }
      })
    );
  }

  /** "just now", "5 min ago", "3 hr ago", "2 days ago", then a date. */
  function timeAgo(value) {
    const date = value instanceof Date ? value : new Date(value);
    const seconds = Math.max(0, Math.round((Date.now() - date.getTime()) / 1000));
    if (seconds < 60) return "just now";
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `${minutes} min ago`;
    const hours = Math.round(minutes / 60);
    if (hours < 24) return `${hours} hr ago`;
    const days = Math.round(hours / 24);
    if (days < 7) return `${days} day${days === 1 ? "" : "s"} ago`;
    return date.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
  }

  // Yes/No radio groups use value="true" / value="false".
  function readYesNo(form, name) {
    const value = form.elements[name].value;
    return value === "true" ? true : value === "false" ? false : null;
  }

  function setYesNo(form, name, answer) {
    inputsFor(form, name).forEach((radio) => {
      radio.checked = answer !== null && answer !== undefined && radio.value === String(answer);
    });
  }

  function showAlert(box, type, message) {
    box.className = `alert alert-${type}`;
    box.textContent = message;
    box.classList.remove("d-none");
  }

  function hideAlert(box) {
    box.classList.add("d-none");
    box.textContent = "";
  }

  /** Disable a submit button and show a spinner; returns a function that restores it. */
  function busy(button, label) {
    const original = button.innerHTML;
    button.disabled = true;
    button.innerHTML =
      '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>';
    button.append(label);
    return () => {
      button.disabled = false;
      button.innerHTML = original;
    };
  }

  window.Api = {
    API_BASE_URL,
    ROLE_LABELS,
    REQUEST_STATUS_BADGES,
    session,
    request,
    download,
    fetchBlob,
    homeFor,
    nextPage,
    goToLogin,
    requireLogin,
    logout,
    clearFieldErrors,
    showFieldErrors,
    clearErrorsOnEdit,
    readYesNo,
    setYesNo,
    timeAgo,
    showAlert,
    hideAlert,
    busy,
  };
})();
