// Store Credit page: clicking a customer opens a modal with their payment
// history, loaded from sales:credit_history.
(function () {
  const modalEl = document.getElementById("creditHistoryModal");
  if (!modalEl || !window.bootstrap) return;
  const modal = bootstrap.Modal.getOrCreateInstance(modalEl);
  const body = modalEl.querySelector("[data-ch-body]");
  const nameEl = modalEl.querySelector("[data-ch-name]");
  const logLink = modalEl.querySelector("[data-ch-log]");
  const payBtn = modalEl.querySelector("[data-ch-pay]");
  let request = 0;

  function message(text, cls) {
    body.innerHTML = "";
    const div = document.createElement("div");
    div.className = "text-center py-5 " + cls;
    div.textContent = text;
    body.appendChild(div);
  }

  document.addEventListener("click", function (event) {
    const trigger = event.target.closest("[data-credit-history]");
    if (!trigger) return;
    event.preventDefault();
    const mine = ++request;
    nameEl.textContent = trigger.dataset.customerName || "";
    logLink.href = trigger.dataset.logUrl || "#";
    if (trigger.dataset.payTarget) {
      payBtn.dataset.bsTarget = trigger.dataset.payTarget;
      payBtn.classList.remove("d-none");
    } else {
      payBtn.classList.add("d-none");
    }
    message("Loading…", "text-muted");
    modal.show();
    fetch(trigger.dataset.creditHistory, { headers: { "X-Requested-With": "XMLHttpRequest" }, credentials: "same-origin" })
      .then(function (resp) {
        if (!resp.ok) throw new Error(resp.status);
        return resp.text();
      })
      .then(function (html) {
        if (mine === request) body.innerHTML = html;
      })
      .catch(function () {
        if (mine === request) message("Could not load the history. Please try again.", "text-danger");
      });
  });
})();
