/**
 * Warnings while typing on the product form (templates/inventory/product_form.html).
 * The server checks the first two again when saving.
 * - A product name that is already registered.
 * - A variation row that repeats another row or a registered variation. Saving
 *   waits until it is changed, because chosen photos are lost when a page
 *   comes back with errors.
 * - A selling price that is not higher than the cost. Only a warning.
 */
(function () {
  "use strict";

  const form = document.getElementById("product-form");
  if (!form) return;
  const rowsBody = form.querySelector('[data-rows="var"] [data-rows-body]');
  const rows = () => (rowsBody ? [...rowsBody.querySelectorAll("[data-row]")] : []);
  const field = (row, name) => row.querySelector(`[name$="-${name}"]`);
  // Same as normalize_name() on the server.
  const normal = (text) => (text || "").trim().replace(/\s+/g, " ").toLowerCase();

  function showWarning(box, text) {
    if (!box) return;
    if (box.textContent !== text) box.textContent = text;
    box.classList.toggle("d-none", !text);
  }

  // ---------- Selling price and cost ----------

  function priceWarning(cost, selling) {
    if (!cost || !selling || cost.disabled || cost.value === "" || selling.value === "") return "";
    const loss = Number(cost.value) - Number(selling.value);
    if (!(loss >= 0)) return "";
    return loss === 0
      ? "The selling price is the same as the cost, so there is no profit."
      : `The selling price is lower than the cost: a loss of ₱${loss.toFixed(2)} for each one sold.`;
  }

  // ---------- Repeated variations ----------

  const isFilled = (row) =>
    [...row.querySelectorAll("input, select")].some((i) => !i.name.endsWith("-unit_of_measurement") && i.value.trim());

  /** Same rule as the server: a blank name becomes the country or manufacturer. */
  function keyOf(row) {
    const country = field(row, "country_of_origin").value;
    const manufacturer = field(row, "manufacturer");
    const maker = manufacturer.value ? manufacturer.selectedOptions[0].text : "";
    const name = field(row, "variation").value.trim() || country.trim() || maker;
    return normal(name) ? JSON.stringify([normal(name), normal(country), manufacturer.value]) : "";
  }

  function registeredKeys() {
    const existing = document.getElementById("existing-variation"); // a single product getting its first variations
    return new Set(
      [...document.querySelectorAll("#registered-variations [data-variation]")]
        .filter((el) => !el.closest("[data-other-product]"))
        .map((el) => [normal(el.dataset.variation || (existing && existing.value)), normal(el.dataset.country), el.dataset.manufacturer])
        .filter(([name]) => name)
        .map((key) => JSON.stringify(key))
    );
  }

  /** Mark repeated rows and return the first one. While typing, a row that so
   *  far only has details copied from the row above is left alone. */
  function checkRows(saving) {
    const registered = registeredKeys();
    const seen = new Set();
    let first = null;
    rows().forEach((row) => {
      const name = field(row, "variation");
      const started = saving || name.value.trim() || field(row, "country_of_origin").value.trim();
      const key = !name.disabled && isFilled(row) ? keyOf(row) : "";
      let text = "";
      if (key && started) {
        if (registered.has(key)) text = "Already registered: this product has a variation with the same name, country and manufacturer.";
        else if (seen.has(key)) text = "Same as a row above. Change the name, country or manufacturer, or remove this row.";
      }
      if (key) seen.add(key);
      if (text && !first) first = row;
      showWarning(row.querySelector("[data-duplicate-warning]"), text);
      showWarning(row.querySelector("[data-price-warning]"), priceWarning(field(row, "cost_price"), field(row, "selling_price")));
    });
    return first;
  }

  function check() {
    checkRows(false);
    showWarning(
      document.getElementById("single-price-warning"),
      priceWarning(document.getElementById("id_cost_price"), document.getElementById("id_selling_price"))
    );
  }

  /** True when a row is repeated; shows it. */
  function stopForRepeatedRow() {
    const row = checkRows(true);
    if (!row) return false;
    row.scrollIntoView({ behavior: "smooth", block: "center" });
    field(row, "variation").focus({ preventScroll: true });
    return true;
  }

  form.addEventListener("input", check);
  form.addEventListener("change", check);
  if (rowsBody) new MutationObserver((changes) => {
    if (changes.some((c) => c.target === rowsBody)) check(); // a row was added or removed
  }).observe(rowsBody, { childList: true });
  form.addEventListener("submit", (e) => {
    if (!stopForRepeatedRow()) return;
    e.preventDefault();
    e.stopImmediatePropagation();
  }, true);

  // ---------- Product name already registered ----------

  const nameBox = document.getElementById("name-check");
  if (nameBox) {
    const inputs = ["name", "category", "brand"].map((name) => document.getElementById(`id_${name}`));
    let timer = null;
    let latest = 0;

    async function checkName() {
      const mine = ++latest;
      let html = "";
      if (inputs[0].value.trim()) {
        const query = new URLSearchParams(inputs.map((input) => [input.name, input.value]));
        try {
          const response = await fetch(`${nameBox.dataset.url}?${query}`);
          if (response.ok && !response.redirected) html = await response.text();
        } catch (error) { /* offline: the server still checks when saving */ }
      }
      if (mine !== latest) return; // something else was typed meanwhile
      nameBox.innerHTML = html;
      check();
    }

    inputs.forEach((input, i) => {
      input.addEventListener(i ? "change" : "input", () => {
        const old = document.getElementById("already-registered"); // about what was typed before
        if (old) old.remove();
        clearTimeout(timer);
        timer = setTimeout(checkName, i ? 0 : 400);
      });
    });
  }

  // "Add as a variation": send the rows already typed to the existing product.
  document.addEventListener("click", (e) => {
    const button = e.target.closest("[data-add-to-existing]");
    if (!button) return;
    const typed = rows().some((row) => !field(row, "variation").disabled && isFilled(row));
    if (!typed && button.href) return; // nothing typed yet: just open its page
    e.preventDefault();
    if (stopForRepeatedRow() || !form.reportValidity()) return;
    form.append(Object.assign(document.createElement("input"), { type: "hidden", name: "variation_of", value: button.dataset.addToExisting }));
    form.submit();
  });

  check();
})();
