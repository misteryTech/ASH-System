/**
 * Live order status for customers (Shop page notices and the order page).
 * Every element with data-order-status="<status url>" is checked every few
 * seconds (paused while the tab is hidden). When the cashier opens the order
 * the "serving" line appears; when it is paid, cancelled or expired the
 * order page reloads to show the result, and a Shop page notice shows it for
 * a few seconds and then disappears.
 */
(function () {
  "use strict";

  const watched = Array.from(document.querySelectorAll("[data-order-status]"));
  if (!watched.length) return;
  const INTERVAL = 3000;
  const NOTICE_SECONDS = 5; // how long "paid — thank you" stays on the Shop page
  let timer = null;

  function done(box, state) {
    if (box.hasAttribute("data-reload")) {
      window.location.reload();
      return;
    }
    const code = box.dataset.code || "";
    const text = box.querySelector("[data-live-text]");
    const action = box.querySelector("[data-live-action]");
    box.classList.remove("alert-warning", "alert-info");
    if (state.status === "PAID") {
      box.classList.add("alert-success");
      text.innerHTML = '<i class="bi bi-check-circle-fill me-1"></i>';
      text.append(`Order #${code} is paid${state.receipt ? ` (receipt ${state.receipt})` : ""} — thank you!`);
    } else {
      box.classList.add("alert-secondary");
      text.innerHTML = '<i class="bi bi-x-circle me-1"></i>';
      text.append(`Order #${code} ${state.status === "CANCELLED" ? "was cancelled" : "expired"}${state.reason ? `: ${state.reason}` : "."}`);
    }
    if (action) action.remove();
    // The order is finished: show the result briefly, then take the notice away.
    setTimeout(() => {
      box.style.transition = "opacity .6s ease, max-height .6s ease, margin .6s ease, padding .6s ease";
      box.style.overflow = "hidden";
      box.style.maxHeight = box.offsetHeight + "px";
      requestAnimationFrame(() => {
        box.style.opacity = "0";
        box.style.maxHeight = "0";
        box.style.margin = "0";
        box.style.paddingTop = box.style.paddingBottom = "0";
      });
      setTimeout(() => box.remove(), 700);
    }, NOTICE_SECONDS * 1000);
  }

  function serving(box, name) {
    const line = box.querySelector("[data-live-serving]");
    if (!line) return;
    line.classList.toggle("d-none", !name);
    const who = line.querySelector("[data-live-who]");
    if (who) who.textContent = name;
    if (name && !box.classList.contains("alert-info") && box.classList.contains("alert-warning")) {
      box.classList.replace("alert-warning", "alert-info");
    }
  }

  function check() {
    const pending = watched.filter((box) => box.dataset.status === "PENDING");
    if (!pending.length) return stop();
    pending.forEach((box) => {
      fetch(box.dataset.orderStatus, { cache: "no-store", headers: { Accept: "application/json" } })
        .then((resp) => (resp.ok ? resp.json() : null))
        .then((state) => {
          if (!state) return;
          serving(box, state.serving);
          if (state.status !== box.dataset.status) {
            box.dataset.status = state.status;
            done(box, state);
          }
        })
        .catch(() => {}); // offline for a moment: try again next time
    });
  }

  function start() {
    if (!timer) timer = setInterval(check, INTERVAL);
  }

  function stop() {
    clearInterval(timer);
    timer = null;
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stop();
    else {
      check();
      start();
    }
  });
  start();
})();
