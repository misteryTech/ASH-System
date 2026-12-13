/**
 * Manual journal entry (templates/accounting/journal_form.html): add and
 * remove lines, keep the debit and credit totals live, and allow "Post"
 * only when debits equal credits and are above zero. The server checks the
 * same rules again when the entry is posted.
 */
(function () {
  "use strict";

  const form = document.getElementById("journalForm");
  if (!form) return;

  const body = form.querySelector("[data-lines]");
  const totalDebitEl = form.querySelector("[data-total-debit]");
  const totalCreditEl = form.querySelector("[data-total-credit]");
  const statusEl = form.querySelector("[data-balance-status]");
  const postButton = form.querySelector("[data-post-button]");
  const peso = (cents) => "₱" + (cents / 100).toLocaleString("en-PH", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  // Work in centavos so 0.1 + 0.2 adds up exactly.
  function cents(input) {
    const value = parseFloat(input.value);
    return Number.isFinite(value) && value > 0 ? Math.round(value * 100) : 0;
  }

  function refresh() {
    let debit = 0;
    let credit = 0;
    let bothSides = false;
    body.querySelectorAll("[data-line]").forEach((row) => {
      const d = cents(row.querySelector("[data-debit]"));
      const c = cents(row.querySelector("[data-credit]"));
      debit += d;
      credit += c;
      if (d && c) bothSides = true;
    });
    totalDebitEl.textContent = peso(debit);
    totalCreditEl.textContent = peso(credit);
    const balanced = debit === credit && debit > 0 && !bothSides;
    statusEl.classList.toggle("alert-success", balanced);
    statusEl.classList.toggle("alert-warning", !balanced);
    if (bothSides) {
      statusEl.textContent = "A line has both a debit and a credit. Use one side per line.";
    } else if (debit === 0 && credit === 0) {
      statusEl.textContent = "Enter the amounts. Debits must equal credits before the entry can be posted.";
    } else if (balanced) {
      statusEl.textContent = "Balanced: debits equal credits (" + peso(debit) + ").";
    } else {
      statusEl.textContent = "Not balanced: difference " + peso(Math.abs(debit - credit)) + ". You can save a draft and finish it later.";
    }
    postButton.disabled = !balanced;
  }

  form.querySelector("[data-add-line]").addEventListener("click", () => {
    const rows = body.querySelectorAll("[data-line]");
    const copy = rows[rows.length - 1].cloneNode(true);
    copy.querySelectorAll("input").forEach((input) => (input.value = ""));
    copy.querySelector("select").value = "";
    body.appendChild(copy);
    copy.querySelector("select").focus();
    refresh();
  });

  body.addEventListener("click", (event) => {
    const button = event.target.closest("[data-remove-line]");
    if (!button) return;
    const rows = body.querySelectorAll("[data-line]");
    const row = button.closest("[data-line]");
    if (rows.length > 2) {
      row.remove();
    } else {
      row.querySelectorAll("input").forEach((input) => (input.value = ""));
      row.querySelector("select").value = "";
    }
    refresh();
  });

  // Typing a debit clears the credit on the same line, and the other way round.
  body.addEventListener("input", (event) => {
    const row = event.target.closest("[data-line]");
    if (row && event.target.matches("[data-debit]") && event.target.value) row.querySelector("[data-credit]").value = "";
    if (row && event.target.matches("[data-credit]") && event.target.value) row.querySelector("[data-debit]").value = "";
    refresh();
  });

  refresh();
})();
