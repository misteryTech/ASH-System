/**
 * Product registration (templates/inventory/product_form.html):
 * - Single Product / With Variations switch. Inputs of the hidden mode are
 *   disabled, so they are neither required nor sent.
 * - Add/remove rows for Specifications and Variations.
 * - "Copy variations from" fills rows with another item's variations.
 */
(function () {
  "use strict";

  const form = document.getElementById("product-form");
  if (!form) return;

  // ---------- Single / variations ----------

  function show(selector, visible) {
    form.querySelectorAll(selector).forEach((el) => {
      el.classList.toggle("d-none", !visible);
      el.querySelectorAll("input, select, textarea").forEach((input) => {
        if (input.type !== "hidden") input.disabled = !visible;
      });
    });
  }

  const typeInputs = form.querySelectorAll('input[name="registration_type"]');
  const addingVariations = !!form.querySelector('input[name="variation_of"]');
  function applyType() {
    const checked = form.querySelector('input[name="registration_type"]:checked');
    const variations = addingVariations || (!!checked && checked.value === "variations");
    show("[data-single-only]", !variations);
    show("[data-variations-only]", variations);
  }
  typeInputs.forEach((input) => input.addEventListener("change", applyType));
  applyType();

  // ---------- Editing: switch to another variation ----------

  let changed = false;
  form.addEventListener("input", () => { changed = true; });
  form.addEventListener("change", () => { changed = true; });
  form.querySelectorAll("[data-switch-variation]").forEach((link) => {
    link.addEventListener("click", (e) => {
      if (!changed) return;
      e.preventDefault();
      window.appConfirm("Your changes to this variation are not saved yet. Leave without saving?").then((ok) => {
        if (ok) window.location.href = link.href;
      });
    });
  });

  // ---------- Rows ----------

  const COPIED_FROM_ROW_ABOVE = ["manufacturer", "unit_of_measurement", "cost_price", "selling_price", "reorder_level", "location"];
  const field = (row, name) => row.querySelector(`[name$="-${name}"]`);

  function addRow(box) {
    const body = box.querySelector("[data-rows-body]");
    const total = form.elements.namedItem(`${box.dataset.rows}-TOTAL_FORMS`);
    const above = body.lastElementChild;
    const holder = document.createElement("template");
    holder.innerHTML = box.querySelector("template").innerHTML.replaceAll("__prefix__", total.value);
    const row = holder.content.querySelector("[data-row]");
    total.value = Number(total.value) + 1;
    body.append(row);
    // Include locations and manufacturers added with "+ New" since the page loaded.
    ["location", "manufacturer"].forEach((name) => {
      const select = field(row, name);
      if (select) select.replaceChildren(...[...document.getElementById(`id_${name}`).options].map((o) => new Option(o.text, o.value)));
    });
    if (above && box.dataset.rows === "var") {
      COPIED_FROM_ROW_ABOVE.forEach((name) => {
        field(row, name).value = field(above, name).value;
      });
    }
    (field(row, "variation") || row.querySelector("input")).focus();
    return row;
  }

  const copyFrom = document.getElementById("copy-variations");
  if (copyFrom) {
    const groups = JSON.parse(document.getElementById("reusable-variations").textContent);
    const box = copyFrom.closest("[data-rows]");
    const rowsNow = () => [...box.querySelectorAll("[data-rows-body] [data-row]")];
    copyFrom.addEventListener("change", () => {
      const group = groups.find((g) => String(g.id) === copyFrom.value);
      if (!group) return;
      rowsNow().forEach((row) => {
        if (![...row.querySelectorAll("input, select")].some((input) => !input.name.endsWith("-unit_of_measurement") && input.value.trim())) row.remove();
      });
      // Same name, country and manufacturer = the same variation.
      const keyOf = (name, country, manufacturer) => [name, country, manufacturer].map((v) => String(v).trim().toLowerCase()).join("|");
      const used = new Set(rowsNow().map((row) => keyOf(...["variation", "country_of_origin", "manufacturer"].map((n) => field(row, n).value))));
      group.rows.forEach((values) => {
        const key = keyOf(values.variation, values.country_of_origin, values.manufacturer);
        if (used.has(key)) return; // already in the table
        used.add(key);
        const row = addRow(box);
        field(row, "variation").value = values.variation;
        field(row, "country_of_origin").value = values.country_of_origin;
        field(row, "manufacturer").value = values.manufacturer;
      });
      copyFrom.value = "";
      const unpriced = rowsNow().find((row) => !field(row, "cost_price").value);
      if (unpriced) field(unpriced, "cost_price").focus();
    });
  }

  form.querySelectorAll("[data-rows]").forEach((box) => {
    box.addEventListener("click", (e) => {
      if (e.target.closest("[data-row-add]")) addRow(box);
      const remove = e.target.closest("[data-row-remove]");
      if (remove) remove.closest("[data-row]").remove(); // the server skips missing rows
    });
    // Enter (also sent by barcode scanners) moves on instead of saving the product.
    box.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || e.target.tagName !== "INPUT" || e.target.type === "file") return;
      e.preventDefault();
      const inputs = [...box.querySelectorAll("[data-rows-body] input:not([type=file])")];
      const next = inputs[inputs.indexOf(e.target) + 1];
      if (next) next.focus();
      else if (e.target.value.trim()) addRow(box);
    });
  });

  // ---------- Picture of a variation ----------

  form.addEventListener("change", (e) => {
    const box = e.target.closest(".variation-picture");
    if (!box) return;
    const file = e.target.files[0];
    const preview = box.querySelector("[data-picture-preview]");
    if (preview.src) URL.revokeObjectURL(preview.src);
    if (file) preview.src = URL.createObjectURL(file);
    else preview.removeAttribute("src");
    preview.classList.toggle("d-none", !file);
    box.querySelector("[data-picture-placeholder]").classList.toggle("d-none", !!file);
  });

  // ---------- Units of known attributes, e.g. Voltage -> V ----------

  const units = new Map(
    [...document.querySelectorAll("#spec-attributes option")].map((o) => [o.value.toLowerCase(), o.dataset.unit])
  );
  function showUnit(input) {
    const label = input.closest("[data-row]").querySelector("[data-unit-label]");
    const unit = units.get(input.value.trim().toLowerCase()) || "";
    label.textContent = unit;
    label.classList.toggle("d-none", !unit);
  }
  const specs = form.querySelector('[data-rows="spec"]');
  if (!specs) return; // Edit Main Product has no specifications
  specs.addEventListener("input", (e) => {
    if (e.target.name.endsWith("-attribute")) showUnit(e.target);
  });
  specs.querySelectorAll('[data-rows-body] [name$="-attribute"]').forEach(showUnit);
})();
