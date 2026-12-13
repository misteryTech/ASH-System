/**
 * Daily cash closing (templates/accounting/cash_closing.html): multiplies
 * each bill/coin count by its value and shows the counted total and the
 * over/short against the expected cash. The server recalculates everything
 * when the drawer is closed.
 */
(function () {
  "use strict";

  const form = document.getElementById("cashCountForm");
  if (!form) return;

  const toCents = (text) => Math.round(parseFloat(text || "0") * 100);
  const peso = (cents) => {
    const text = "₱" + (Math.abs(cents) / 100).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return cents < 0 ? "(" + text + ")" : text;
  };
  const expected = toCents(form.dataset.expected);
  const countedEl = form.querySelector("[data-counted]");
  const differenceEl = form.querySelector("[data-difference]");

  function refresh() {
    let counted = 0;
    form.querySelectorAll("[data-denomination]").forEach((input) => {
      const count = Math.max(parseInt(input.value, 10) || 0, 0);
      const amount = count * toCents(input.dataset.denomination);
      counted += amount;
      input.closest("tr").querySelector("[data-line-amount]").textContent = peso(amount);
    });
    const difference = counted - expected;
    countedEl.textContent = peso(counted);
    differenceEl.textContent = difference === 0 ? "Balanced" : peso(difference) + (difference > 0 ? " over" : " short");
    differenceEl.classList.toggle("text-success", difference > 0);
    differenceEl.classList.toggle("text-danger", difference < 0);
  }

  form.addEventListener("input", refresh);
  refresh();
})();
