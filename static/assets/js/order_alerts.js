/**
 * New counter order alert for cashiers (anyone who can sell at the POS), on
 * every page: a pop-up card, a short chime, the sidebar count and the tab
 * title. Checks sales:counter_orders_state every few seconds while the tab
 * is visible. Orders already announced are remembered (per user, shared by
 * all tabs) so each order is announced once.
 */
(function () {
  "use strict";

  const root = document.getElementById("order-alert-root");
  if (!root || !window.bootstrap) return;
  const INTERVAL = 5000;
  const SEEN_KEY = `order-alerts-seen:${root.dataset.user}`;
  const MUTE_KEY = `order-alerts-muted:${root.dataset.user}`;
  const baseTitle = document.title;
  let titleTimer = null;
  let timer = null;

  const loadSeen = () => {
    try {
      return new Set(JSON.parse(localStorage.getItem(SEEN_KEY) || "[]"));
    } catch (e) {
      return new Set();
    }
  };
  const saveSeen = (ids) => localStorage.setItem(SEEN_KEY, JSON.stringify([...ids].slice(-200)));
  const muted = () => localStorage.getItem(MUTE_KEY) === "1";

  function chime() {
    if (muted()) return;
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      const ctx = new Ctx();
      [880, 1175].forEach((freq, i) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.frequency.value = freq;
        osc.type = "sine";
        const t = ctx.currentTime + i * 0.18;
        gain.gain.setValueAtTime(0.0001, t);
        gain.gain.exponentialRampToValueAtTime(0.25, t + 0.02);
        gain.gain.exponentialRampToValueAtTime(0.0001, t + 0.35);
        osc.connect(gain).connect(ctx.destination);
        osc.start(t);
        osc.stop(t + 0.4);
      });
      setTimeout(() => ctx.close(), 1000);
    } catch (e) {
      /* the browser blocked sound until the page is clicked */
    }
  }

  function flashTitle(count) {
    clearInterval(titleTimer);
    let on = false;
    titleTimer = setInterval(() => {
      document.title = (on = !on) ? `(${count}) New order!` : baseTitle;
    }, 1000);
    const stopFlash = () => {
      clearInterval(titleTimer);
      document.title = baseTitle;
      window.removeEventListener("focus", stopFlash);
    };
    window.addEventListener("focus", stopFlash);
    if (document.hasFocus()) setTimeout(stopFlash, 6000);
  }

  function node(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function toast(order, extra) {
    const t = node("div", "toast border-0 shadow-lg");
    t.setAttribute("role", "alert");
    t.setAttribute("aria-live", "assertive");
    const head = node("div", "toast-header bg-warning text-dark");
    head.innerHTML = '<i class="bi bi-bell-fill me-2"></i>';
    head.append(node("strong", "me-auto", extra ? `${extra} new orders` : "New counter order"));
    const mute = node("button", "btn btn-sm btn-link text-dark p-0 me-2");
    mute.type = "button";
    mute.title = muted() ? "Turn sound on" : "Turn sound off";
    mute.innerHTML = muted() ? '<i class="bi bi-volume-mute"></i>' : '<i class="bi bi-volume-up"></i>';
    mute.addEventListener("click", () => {
      localStorage.setItem(MUTE_KEY, muted() ? "0" : "1");
      mute.title = muted() ? "Turn sound on" : "Turn sound off";
      mute.innerHTML = muted() ? '<i class="bi bi-volume-mute"></i>' : '<i class="bi bi-volume-up"></i>';
    });
    const close = node("button", "btn-close");
    close.type = "button";
    close.setAttribute("data-bs-dismiss", "toast");
    close.setAttribute("aria-label", "Close");
    head.append(mute, close);

    const body = node("div", "toast-body bg-white");
    const line = node("div", "d-flex align-items-baseline gap-2");
    line.append(node("span", "fs-4 fw-bold text-primary", `#${order.code}`));
    line.append(node("span", "text-muted small", order.name || "No name given"));
    body.append(line);
    body.append(node("div", "small mb-2", `${order.items} item${order.items === 1 ? "" : "s"} · ₱${order.total}`));
    const actions = node("div", "d-flex gap-2");
    const open = node("a", "btn btn-sm btn-success flex-grow-1");
    open.href = `${root.dataset.posUrl}?order=${order.id}`;
    open.innerHTML = '<i class="bi bi-cash-coin me-1"></i>Open in POS';
    const all = node("a", "btn btn-sm btn-outline-primary", "All orders");
    all.href = root.dataset.listUrl;
    actions.append(open, all);
    body.append(actions);

    t.append(head, body);
    root.append(t);
    const instance = bootstrap.Toast.getOrCreateInstance(t, { autohide: false });
    t.addEventListener("hidden.bs.toast", () => t.remove());
    instance.show();
  }

  function updateBadge(count) {
    const badge = document.getElementById("counter-orders-badge");
    if (!badge) return;
    badge.textContent = String(count);
    badge.classList.toggle("d-none", count === 0);
  }

  function check() {
    if (document.hidden) return;
    fetch(root.dataset.stateUrl, { cache: "no-store", credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((state) => {
        if (!state || !state.orders) return;
        updateBadge(state.orders.length);
        const seen = loadSeen();
        // Not already announced, and nobody has opened them yet.
        const fresh = state.orders.filter((o) => !seen.has(o.id) && !o.serving);
        state.orders.forEach((o) => seen.add(o.id));
        saveSeen(seen);
        if (!fresh.length) return;
        if (fresh.length <= 3) fresh.forEach((o) => toast(o));
        else toast(fresh[fresh.length - 1], fresh.length);
        chime();
        flashTitle(fresh.length);
      })
      .catch(() => {});
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) check();
  });
  check();
  timer = setInterval(check, INTERVAL);
})();
