/**
 * Point of Sale screen (templates/sales/pos.html).
 * Products come from the page (json_script). The cart lives in localStorage so
 * it survives a refresh or a rejected checkout; the server re-checks every
 * price and stock level at checkout, so nothing here is trusted.
 */
(function () {
  "use strict";

  const products = JSON.parse(document.getElementById("pos-products").textContent);
  const byId = new Map(products.map((p) => [p.id, p]));
  const byCode = new Map();
  products.forEach((p) => {
    byCode.set(p.code.toLowerCase(), p);
    byCode.set(p.sku.toLowerCase(), p);
  });

  const el = (id) => document.getElementById(id);
  const grid = el("pos-grid");
  const search = el("pos-search");
  const inStockOnly = el("pos-in-stock-only");
  const tendered = el("pos-tendered");
  const peso = new Intl.NumberFormat("en-PH", { style: "currency", currency: "PHP" });
  const cents = (value) => Math.round(parseFloat(value || "0") * 100);
  const money = (c) => peso.format(c / 100);

  let category = "";
  let cart = load();

  // ---------- customer & discount (kept with the cart) ----------

  const customers = JSON.parse(el("pos-customers").textContent);
  const customersById = new Map(customers.map((c) => [c.id, c]));
  const settings = JSON.parse(el("pos-settings").textContent);
  const META_KEY = `${window.POS_CART_KEY}:meta`;
  let meta = loadMeta();

  function loadMeta() {
    try {
      const saved = JSON.parse(localStorage.getItem(META_KEY) || "{}");
      if (saved.customerId && !customersById.has(saved.customerId)) saved.customerId = null;
      if (saved.discount && !settings.canDiscount) saved.discount = null;
      // order: a counter order from the Shop page being charged ({id, label, note}).
      return { customerId: saved.customerId || null, discount: saved.discount || null, order: saved.order || null };
    } catch (e) {
      return { customerId: null, discount: null, order: null };
    }
  }

  function saveMeta() {
    localStorage.setItem(META_KEY, JSON.stringify(meta));
  }

  function selectedCustomer() {
    return meta.customerId ? customersById.get(meta.customerId) : null;
  }

  // ---------- cart storage ----------

  function load() {
    try {
      const saved = JSON.parse(localStorage.getItem(window.POS_CART_KEY) || "[]");
      return saved.filter((line) => byId.has(line.id) && line.qty > 0);
    } catch (e) {
      return [];
    }
  }

  function save() {
    localStorage.setItem(window.POS_CART_KEY, JSON.stringify(cart));
  }

  function qtyInCart(id) {
    const line = cart.find((l) => l.id === id);
    return line ? line.qty : 0;
  }

  function setQty(id, qty) {
    const product = byId.get(id);
    qty = Math.max(0, Math.min(Math.floor(qty) || 0, product.stock));
    const line = cart.find((l) => l.id === id);
    if (qty === 0) cart = cart.filter((l) => l.id !== id);
    else if (line) line.qty = qty;
    else cart.push({ id, qty });
    save();
    render();
  }

  let lastAddedId = null;

  function add(id) {
    const product = byId.get(id);
    if (!product || product.stock <= 0) return;
    if (qtyInCart(id) >= product.stock) {
      flash(`Only ${product.stock} of "${product.name}" in stock.`);
      return;
    }
    lastAddedId = id;
    setQty(id, qtyInCart(id) + 1);
    const summary = el("pos-cart-summary");
    summary.classList.remove("pos-bump");
    void summary.offsetWidth; // restart the animation
    summary.classList.add("pos-bump");
  }

  // ---------- catalog ----------

  function node(tag, className, text) {
    const n = document.createElement(tag);
    if (className) n.className = className;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function card(p) {
    const out = p.stock <= 0;
    const c = node("div", "pos-card" + (out ? " is-out" : ""));

    const media = node("div", "pos-card-img");
    if (p.image) {
      const img = node("img");
      img.src = p.image;
      img.alt = p.name;
      img.loading = "lazy";
      media.append(img);
    } else {
      media.append(node("i", "bi bi-box-seam"));
    }
    const inCart = qtyInCart(p.id);
    if (inCart) media.append(node("span", "badge bg-primary", `${inCart} in cart`));
    c.append(media);

    const body = node("div", "pos-card-body");
    if (p.brand) body.append(node("div", "pos-card-brand", p.brand));
    body.append(node("div", "pos-card-name", p.name));
    body.append(node("div", "text-muted small", p.sku));
    const price = node("div", "pos-card-price", money(cents(p.price)));
    if (p.regular) price.append(node("s", "", money(cents(p.regular))));
    body.append(price);
    const stockText = out ? "Out of stock" : p.low ? `Only ${p.stock} left` : `${p.stock} in stock`;
    body.append(node("div", "pos-card-stock " + (out ? "text-danger" : p.low ? "text-warning" : "text-success"), stockText));

    const button = node("button", "btn btn-sm mt-2 " + (out ? "btn-secondary" : "btn-primary"));
    button.type = "button";
    button.disabled = out || inCart >= p.stock;
    button.innerHTML = out ? "Out of stock" : '<i class="bi bi-cart-plus me-1"></i>Add to cart';
    button.addEventListener("click", () => add(p.id));
    body.append(button);
    c.append(body);
    return c;
  }

  function matches(p, terms) {
    if (category && String(p.category) !== category) return false;
    if (inStockOnly.checked && p.stock <= 0) return false;
    const haystack = `${p.name} ${p.sku} ${p.code} ${p.brand}`.toLowerCase();
    return terms.every((t) => haystack.includes(t));
  }

  function renderCatalog() {
    const terms = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    const shown = products.filter((p) => matches(p, terms));
    grid.replaceChildren(...shown.map(card));
    el("pos-no-results").classList.toggle("d-none", shown.length > 0);
    el("pos-result-count").textContent = `${shown.length} product${shown.length === 1 ? "" : "s"}`;
  }

  // ---------- cart panel ----------

  function cartLine(line) {
    const p = byId.get(line.id);
    const row = node("div", "pos-line");

    const info = node("div", "flex-grow-1");
    info.append(node("div", "pos-line-name", p.name));
    info.append(node("div", "text-muted small", `${money(cents(p.price))} each`));
    row.append(info);

    const qty = node("div", "pos-qty");
    const minus = node("button", "btn btn-sm btn-outline-secondary", "−");
    minus.type = "button";
    minus.setAttribute("aria-label", `One less ${p.name}`);
    minus.addEventListener("click", () => setQty(p.id, line.qty - 1));
    const input = node("input", "form-control form-control-sm");
    input.type = "number";
    input.min = "0";
    input.max = String(p.stock);
    input.value = String(line.qty);
    input.setAttribute("aria-label", `Quantity of ${p.name}`);
    input.addEventListener("change", () => setQty(p.id, parseInt(input.value, 10)));
    const plus = node("button", "btn btn-sm btn-outline-secondary", "+");
    plus.type = "button";
    plus.disabled = line.qty >= p.stock;
    plus.setAttribute("aria-label", `One more ${p.name}`);
    plus.addEventListener("click", () => add(p.id));
    qty.append(minus, input, plus);
    row.append(qty);

    const right = node("div", "text-end");
    right.style.minWidth = "5.5rem";
    right.append(node("div", "fw-bold", money(cents(p.price) * line.qty)));
    const remove = node("button", "btn btn-sm btn-link text-danger p-0", "Remove");
    remove.type = "button";
    remove.addEventListener("click", () => setQty(p.id, 0));
    right.append(remove);
    row.append(right);
    return row;
  }

  function subtotalCents() {
    return cart.reduce((sum, line) => sum + cents(byId.get(line.id).price) * line.qty, 0);
  }

  // percent of an amount in centavos, rounded half-up exactly like the
  // server (services.percent_of), using whole numbers only.
  function percentOf(amountCents, percent) {
    const basisPoints = Math.round(parseFloat(percent) * 100);
    return Math.floor((amountCents * basisPoints + 5000) / 10000);
  }

  const pctText = (value) => `${parseFloat(value)}%`;

  /** {subtotal, discount, total, label} in centavos. One discount per sale:
   *  a manual discount replaces the customer's VIP discount. */
  function pricing() {
    const subtotal = subtotalCents();
    let discount = 0;
    let label = "";
    if (meta.discount) {
      const d = meta.discount;
      discount = d.type === "PERCENT" ? percentOf(subtotal, d.value) : Math.min(cents(d.value), subtotal);
      label = d.type === "PERCENT" ? `Discount (${pctText(d.value)})` : "Discount";
    } else if (selectedCustomer() && parseFloat(selectedCustomer().discount) > 0) {
      discount = percentOf(subtotal, selectedCustomer().discount);
      label = `VIP discount (${pctText(selectedCustomer().discount)})`;
    }
    return { subtotal, discount, total: subtotal - discount, label };
  }

  function totalCents() {
    return pricing().total;
  }

  function isCash() {
    const checked = document.querySelector('input[name="payment_method"]:checked');
    return checked && checked.value === "CASH";
  }

  function paymentMethod() {
    const checked = document.querySelector('input[name="payment_method"]:checked');
    return checked ? checked.value : "CASH";
  }

  // E-wallet and card payments need the transaction number from the GCash /
  // Maya confirmation or the card terminal slip; the server checks it again.
  const REFERENCE_TEXT = {
    E_WALLET: {
      label: "GCash / Maya reference no.",
      placeholder: "e.g. 1012 345 678901",
      help: "Copy the Ref No. from the customer's payment confirmation before completing the sale.",
    },
    CARD: {
      label: "Card approval / transaction no.",
      placeholder: "From the terminal slip",
      help: "Enter the approval or transaction number printed on the card terminal slip.",
    },
  };
  const reference = el("pos-reference");

  function referenceValue() {
    return reference.value.replace(/\s+/g, "").toUpperCase();
  }

  function referenceOk() {
    return /^[A-Z0-9-]{4,64}$/.test(referenceValue());
  }

  function renderCart() {
    el("pos-cart-items").replaceChildren(...cart.map(cartLine));
    el("pos-cart-empty").classList.toggle("d-none", cart.length > 0);
    const units = cart.reduce((n, l) => n + l.qty, 0);
    el("pos-cart-count").textContent = units;
    el("pos-cart-modal-count").textContent = units;
    renderCartSummary(units);

    const price = pricing();
    const total = price.total;
    el("pos-subtotal").textContent = money(price.subtotal);
    el("pos-cart-modal-subtotal").textContent = money(price.subtotal);
    el("pos-discount-row").classList.toggle("d-none", !price.discount);
    el("pos-discount-label").textContent = price.label;
    el("pos-discount-amount").textContent = `−${money(price.discount)}`;
    el("pos-total").textContent = money(total);
    el("pos-cash-box").classList.toggle("d-none", !isCash());
    const refText = REFERENCE_TEXT[paymentMethod()];
    el("pos-reference-box").classList.toggle("d-none", !refText);
    if (refText) {
      el("pos-reference-label").textContent = refText.label;
      reference.placeholder = refText.placeholder;
      el("pos-reference-help").textContent = refText.help;
      reference.classList.toggle("is-invalid", reference.value !== "" && !referenceOk());
    }
    renderCustomer();
    const removeDiscount = el("pos-discount-remove");
    if (removeDiscount) removeDiscount.classList.toggle("d-none", !meta.discount);
    el("pos-customer-field").value = meta.customerId || "";
    el("pos-order-field").value = meta.order ? meta.order.id : "";
    el("pos-order-banner").classList.toggle("d-none", !meta.order);
    if (meta.order) {
      el("pos-order-label").textContent = meta.order.label;
      el("pos-order-note").textContent = meta.order.note ? `Note: ${meta.order.note}` : "";
    }
    el("pos-discount-type").value = meta.discount ? meta.discount.type : "";
    el("pos-discount-value").value = meta.discount ? meta.discount.value : "";
    el("pos-discount-reason").value = meta.discount ? meta.discount.reason : "";

    const paid = cents(tendered.value);
    const change = paid - total;
    const changeEl = el("pos-change");
    changeEl.textContent = tendered.value === "" ? money(0) : change >= 0 ? money(change) : `Short ${money(-change)}`;
    changeEl.classList.toggle("text-danger", tendered.value !== "" && change < 0);

    const onCredit = paymentMethod() === "CREDIT";
    renderCredit(onCredit, total);

    el("pos-submit").disabled =
      cart.length === 0 ||
      (isCash() && (tendered.value === "" || change < 0)) ||
      (!!refText && !referenceOk()) ||
      (onCredit && !!creditProblem(total));
    el("pos-cart-field").value = JSON.stringify(cart);
  }

  // ---------- cart summary (the items are in the Cart Items window) ----------

  function renderCartSummary(units) {
    const summary = el("pos-cart-summary");
    summary.classList.toggle("is-empty", !cart.length);
    if (!cart.length) {
      el("pos-cart-summary-count").textContent = "Cart is empty";
      el("pos-cart-summary-last").textContent = "Scan or tap a product to add it.";
      return;
    }
    const lines = cart.length;
    el("pos-cart-summary-count").textContent =
      `${lines} item${lines === 1 ? "" : "s"} · ${units} pc${units === 1 ? "" : "s"}`;
    const lastLine = cart.find((l) => l.id === lastAddedId) || cart[cart.length - 1];
    const last = byId.get(lastLine.id);
    el("pos-cart-summary-last").textContent = last ? `Last added: ${last.name} × ${lastLine.qty}` : "";
  }

  // ---------- store credit ----------
  // The server checks all of this again (with the customer row locked).

  function creditProblem(total) {
    const c = selectedCustomer();
    if (!c) return "Pick the customer to charge — Store credit needs a registered customer.";
    if (!c.credit) return `${c.name} can't buy on credit (needs an ID on file and a credit limit).`;
    if (total > cents(c.creditAvailable)) {
      return `${c.name} has only ${money(cents(c.creditAvailable))} credit left — this sale is ${money(total)}.`;
    }
    return "";
  }

  function renderCredit(onCredit, total) {
    el("pos-credit-box").classList.toggle("d-none", !onCredit);
    if (!onCredit) return;
    const c = selectedCustomer();
    const problem = creditProblem(total);
    const message = el("pos-credit-message");
    const ready = c && c.credit;
    el("pos-credit-title").textContent = ready ? `Charge to ${c.name}` : "Store credit";
    el("pos-credit-figures").classList.toggle("d-none", !ready);
    message.textContent = problem || "The customer signs the receipt; the amount is added to what they owe.";
    message.className = "small " + (problem ? "text-danger fw-semibold" : "text-muted");
    if (ready) {
      el("pos-credit-limit").textContent = money(cents(c.creditLimit));
      el("pos-credit-balance").textContent = money(cents(c.creditBalance));
      el("pos-credit-available").textContent = money(cents(c.creditAvailable));
      el("pos-credit-after").textContent = money(cents(c.creditBalance) + total);
    }
  }

  function render() {
    renderCatalog();
    renderCart();
  }

  function flash(text) {
    // Modal notice; Enter or OK closes it and focus returns to the search box
    // so the next barcode can be scanned straight away.
    window.appAlert(text, { level: "warning" }).then(() => search.focus());
  }

  // ---------- events ----------

  // Printed labels encode "<code>*<price>", the selling price at print time.
  const LABEL_PRICE = /^(.+)\*(\d{1,9}\.\d{2})$/;

  function checkLabelPrice(product, labelCents) {
    // Compare with the shelf price (before any product sale price), the same
    // number that is printed on the label.
    const current = cents(product.regular || product.price);
    if (labelCents === current) return Promise.resolve(true);
    const charge = cents(product.price);
    const direction = current > labelCents ? "went UP" : "went DOWN";
    const lines = [
      `"${product.name}"`,
      "",
      `Price on the label:  ${money(labelCents)}`,
      `Current price:  ${money(current)}  (${direction} by ${money(Math.abs(current - labelCents))})`,
    ];
    if (charge !== current) lines.push(`Sale price today:  ${money(charge)}`);
    lines.push(
      "",
      "The price may have changed since this label was printed. " +
        `Tell the customer, then proceed at ${money(charge)} or cancel. ` +
        "Please replace the old label afterwards."
    );
    return window.appConfirm(
      lines.join("\n"),
      {
        title: "Label price does not match",
        ok: `Proceed at ${money(charge)}`,
        cancel: "Cancel",
        variant: "warning",
        icon: "bi-exclamation-triangle-fill text-warning",
        focusCancel: true,
      }
    );
  }

  search.addEventListener("input", renderCatalog);
  search.addEventListener("keydown", (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const code = search.value.trim().toLowerCase();
    // A customer's printed order slip (barcode "ORD-<id>"): load that counter order.
    const slip = code.match(/^ord-(\d+)$/);
    if (slip) {
      search.value = "";
      const go = () => { window.location.href = `${location.pathname}?order=${slip[1]}`; };
      if (!cart.length || (meta.order && String(meta.order.id) === slip[1])) {
        go();
      } else {
        window
          .appConfirm("Replace the items in the cart with this customer's order?", { title: "Load counter order", ok: "Load order" })
          .then((yes) => (yes ? go() : search.focus()));
      }
      return;
    }
    const exact = byCode.get(code);
    if (exact) {
      add(exact.id);
      search.value = "";
      renderCatalog();
      return;
    }
    const label = code.match(LABEL_PRICE);
    const labelled = label && byCode.get(label[1]);
    if (labelled) {
      search.value = "";
      renderCatalog();
      const labelCents = cents(label[2]);
      checkLabelPrice(labelled, labelCents).then((proceed) => {
        if (proceed) {
          add(labelled.id);
          // Sold despite an old label: the Owner is told (server checks it again).
          const line = cart.find((l) => l.id === labelled.id);
          if (line && labelCents !== cents(labelled.regular || labelled.price)) {
            line.labelPrice = (labelCents / 100).toFixed(2);
            save();
            renderCart();
          }
        }
        search.focus();
      });
      return;
    }
    const terms = code.split(/\s+/).filter(Boolean);
    const shown = products.filter((p) => matches(p, terms));
    if (shown.length === 1) {
      add(shown[0].id);
      search.value = "";
      renderCatalog();
    } else if (shown.length === 0) {
      flash(`No product found for "${search.value.trim()}".`);
    }
  });

  el("pos-categories").addEventListener("click", (e) => {
    const button = e.target.closest("button[data-category]");
    if (!button) return;
    category = button.dataset.category;
    el("pos-categories").querySelectorAll("button").forEach((b) => {
      b.classList.toggle("btn-primary", b === button);
      b.classList.toggle("btn-outline-primary", b !== button);
    });
    renderCatalog();
  });

  inStockOnly.addEventListener("change", renderCatalog);
  tendered.addEventListener("input", renderCart);
  reference.addEventListener("input", renderCart);
  document.querySelectorAll('input[name="payment_method"]').forEach((r) =>
    r.addEventListener("change", () => {
      // A GCash number must never end up on a card sale (or vice versa).
      reference.value = "";
      renderCart();
      if (REFERENCE_TEXT[paymentMethod()]) reference.focus();
    })
  );

  el("pos-quick-cash").addEventListener("click", (e) => {
    const button = e.target.closest("button[data-cash]");
    if (!button) return;
    const total = totalCents();
    if (button.dataset.cash === "exact") tendered.value = (total / 100).toFixed(2);
    else tendered.value = ((cents(tendered.value) + cents(button.dataset.cash)) / 100).toFixed(2);
    renderCart();
  });

  el("pos-clear").addEventListener("click", () => {
    if (!cart.length) return;
    window
      .appConfirm("Remove all items from the cart?", { title: "Clear cart", ok: "Yes, clear cart", variant: "danger" })
      .then((yes) => {
        if (!yes) return;
        cart = [];
        save();
        meta = { customerId: null, discount: null, order: null };
        saveMeta();
        tendered.value = "";
        reference.value = "";
        render();
        search.focus();
      });
  });

  el("pos-checkout").addEventListener("submit", (e) => {
    renderCart();
    if (el("pos-submit").disabled) {
      e.preventDefault();
      return;
    }
    if (REFERENCE_TEXT[paymentMethod()]) reference.value = referenceValue();
    else reference.value = "";
    el("pos-submit").disabled = true; // no double charge on double click
    el("pos-submit").textContent = "Processing…";
  });

  // ---------- customer picker ----------

  const customerSearch = el("pos-customer-search");
  const customerResults = el("pos-customer-results");

  function renderCustomer() {
    const c = selectedCustomer();
    el("pos-customer-picker").classList.toggle("d-none", !!c);
    const box = el("pos-customer-selected");
    box.classList.toggle("d-none", !c);
    box.classList.toggle("d-flex", !!c);
    if (!c) return;
    el("pos-customer-name").textContent = c.phone ? `${c.name} · ${c.phone}` : c.name;
    const vip = el("pos-customer-vip");
    const isVip = c.vip && parseFloat(c.discount) > 0;
    vip.classList.toggle("d-none", !isVip);
    vip.querySelector("span").textContent = isVip ? `VIP ${pctText(c.discount)} off` : "";
  }

  function pickCustomer(id) {
    meta.customerId = id;
    saveMeta();
    customerSearch.value = "";
    customerResults.classList.add("d-none");
    renderCart();
    const c = selectedCustomer();
    if (c && meta.discount && c.vip && parseFloat(c.discount) > 0) {
      window.appAlert(
        `${c.name} is VIP (${pctText(c.discount)} off), but a manual discount is applied. ` +
          "Remove the manual discount to use the VIP discount instead.",
        { level: "info", title: "Manual discount in use" }
      );
    }
  }

  function customerMatches() {
    const q = customerSearch.value.trim().toLowerCase();
    if (!q) return [];
    return customers.filter((c) => `${c.name} ${c.phone}`.toLowerCase().includes(q)).slice(0, 8);
  }

  function renderCustomerResults() {
    const found = customerMatches();
    const items = found.map((c) => {
      const item = node("button", "list-group-item list-group-item-action d-flex justify-content-between align-items-center");
      item.type = "button";
      const label = node("span", "", c.name);
      if (c.phone) label.append(node("span", "text-muted small ms-2", c.phone));
      item.append(label);
      if (c.vip && parseFloat(c.discount) > 0) item.append(node("span", "badge bg-warning text-dark", `VIP ${pctText(c.discount)}`));
      if (c.credit) item.append(node("span", "badge bg-info text-dark ms-1", `Credit ${money(cents(c.creditAvailable))} left`));
      item.addEventListener("click", () => pickCustomer(c.id));
      return item;
    });
    if (customerSearch.value.trim() && !found.length) {
      items.push(node("div", "list-group-item text-muted small", "No customer found."));
    }
    customerResults.replaceChildren(...items);
    customerResults.classList.toggle("d-none", items.length === 0);
  }

  customerSearch.addEventListener("input", renderCustomerResults);
  customerSearch.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      const found = customerMatches();
      if (found.length) pickCustomer(found[0].id);
    } else if (e.key === "Escape") {
      customerResults.classList.add("d-none");
    }
  });
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#pos-customer-picker")) customerResults.classList.add("d-none");
  });
  el("pos-customer-clear").addEventListener("click", () => {
    meta.customerId = null;
    saveMeta();
    renderCart();
    customerSearch.focus();
  });

  // ---------- discount modal ----------

  const discountModalEl = el("discountModal");
  if (discountModalEl) {
    const input = el("pos-discount-input");
    const reason = el("pos-discount-reason-input");
    const errorBox = el("pos-discount-error");
    const discountType = () => discountModalEl.querySelector('input[name="dtype"]:checked').value;

    function previewDiscount() {
      const type = discountType();
      el("pos-discount-peso").classList.toggle("d-none", type !== "AMOUNT");
      el("pos-discount-pct").classList.toggle("d-none", type !== "PERCENT");
      el("pos-discount-presets").classList.toggle("d-none", type !== "PERCENT");
      const subtotal = subtotalCents();
      const value = input.value;
      if (!value || !(parseFloat(value) > 0)) {
        el("pos-discount-preview").textContent = `Subtotal ${money(subtotal)}`;
        return;
      }
      const amount = type === "PERCENT" ? percentOf(subtotal, value) : Math.min(cents(value), subtotal);
      el("pos-discount-preview").textContent = `−${money(amount)} → total ${money(subtotal - amount)}`;
    }

    function discountError() {
      const type = discountType();
      const value = parseFloat(input.value);
      const subtotal = subtotalCents();
      if (!cart.length) return "Add items to the cart first.";
      if (!(value > 0)) return "Enter a discount more than zero.";
      if (type === "PERCENT" && value > 100) return "A discount cannot be more than 100%.";
      if (type === "AMOUNT" && cents(input.value) > subtotal) return `The discount is more than the subtotal (${money(subtotal)}).`;
      if (settings.discountCap !== null) {
        const cap = parseFloat(settings.discountCap);
        const effective = type === "PERCENT" ? value : (cents(input.value) * 100) / subtotal;
        if (effective > cap + 1e-9) return `The most you can give is ${pctText(cap)}. Ask an Administrator for a bigger discount.`;
      }
      if (!reason.value.trim()) return "Enter the reason for the discount.";
      return "";
    }

    discountModalEl.addEventListener("show.bs.modal", () => {
      const current = meta.discount;
      discountModalEl.querySelector(`#dtype-${current && current.type === "AMOUNT" ? "amount" : "percent"}`).checked = true;
      input.value = current ? current.value : "";
      reason.value = current ? current.reason : "";
      errorBox.classList.add("d-none");
      previewDiscount();
    });
    discountModalEl.addEventListener("shown.bs.modal", () => input.focus());
    discountModalEl.querySelectorAll('input[name="dtype"]').forEach((r) => r.addEventListener("change", previewDiscount));
    input.addEventListener("input", previewDiscount);
    el("pos-discount-presets").addEventListener("click", (e) => {
      const button = e.target.closest("button[data-percent]");
      if (!button) return;
      el("dtype-percent").checked = true;
      input.value = button.dataset.percent;
      previewDiscount();
      reason.focus();
    });

    el("pos-discount-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const problem = discountError();
      errorBox.textContent = problem;
      errorBox.classList.toggle("d-none", !problem);
      if (problem) return;
      meta.discount = {
        type: discountType(),
        value: parseFloat(input.value).toFixed(2),
        reason: reason.value.trim().slice(0, 200),
      };
      saveMeta();
      bootstrap.Modal.getOrCreateInstance(discountModalEl).hide();
      tendered.value = "";
      renderCart();
    });

    el("pos-discount-remove").addEventListener("click", () => {
      meta.discount = null;
      saveMeta();
      tendered.value = "";
      renderCart();
    });
  }

  // ---------- keyboard shortcuts (set by the Administrator) ----------

  const shortcutKeys = settings.shortcuts || {};
  const actionByKey = {};
  Object.entries(shortcutKeys).forEach(([action, key]) => (actionByKey[key] = action));

  function visible(node) {
    return !!node && node.offsetParent !== null;
  }

  function pulse(node) {
    if (!node) return;
    node.classList.remove("pos-key-flash");
    void node.offsetWidth; // restart the animation
    node.classList.add("pos-key-flash");
  }

  function choosePayment(value) {
    const radio = el(`pay-${value}`);
    if (!radio) return;
    if (!radio.checked) {
      radio.checked = true;
      radio.dispatchEvent(new Event("change"));
    }
    pulse(document.querySelector(`label[for="pay-${value}"]`));
    if (value === "CASH") tendered.focus();
  }

  function notReadyReason() {
    if (!cart.length) return "The cart is empty.";
    if (isCash()) return "Enter the cash received (enough to cover the total).";
    if (paymentMethod() === "CREDIT") return creditProblem(totalCents()) || "Check the store credit.";
    return "Enter the transaction / reference number for this payment.";
  }

  const SHORTCUT_ACTIONS = {
    search() {
      search.focus();
      search.select();
    },
    customer() {
      const input = el("pos-customer-search");
      if (!visible(input)) el("pos-customer-clear").click(); // a customer is chosen: change it
      input.focus();
      input.select();
    },
    exact_cash() {
      choosePayment("CASH");
      el("pos-quick-cash").querySelector('[data-cash="exact"]').click();
      pulse(el("pos-quick-cash").querySelector('[data-cash="exact"]'));
    },
    discount() {
      const button = el("pos-discount-btn");
      if (button && visible(button)) button.click();
    },
    pay_cash: () => choosePayment("CASH"),
    pay_ewallet: () => choosePayment("E_WALLET"),
    pay_card: () => choosePayment("CARD"),
    pay_credit: () => choosePayment("CREDIT"),
    complete_sale() {
      renderCart();
      if (el("pos-submit").disabled) {
        flash(`Can't complete the sale yet. ${notReadyReason()}`);
        return;
      }
      el("pos-checkout").requestSubmit(el("pos-submit"));
    },
    clear_cart: () => el("pos-clear").click(),
    view_cart: () => el("pos-cart-summary").click(),
  };

  function pressedKey(e) {
    if (e.ctrlKey || e.metaKey || e.shiftKey) return null;
    if (!e.altKey && /^F([1-9]|10)$/.test(e.key)) return e.key;
    if (e.altKey && /^Digit[1-9]$/.test(e.code)) return `Alt+${e.code.slice(5)}`;
    return null;
  }

  function typingInField(target) {
    return target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
  }

  document.addEventListener("keydown", (e) => {
    // "?" opens the POS helper (shortcuts + tips): anywhere but a box being
    // typed in; in the (usually focused) search box only while it is empty.
    const helpKeyAllowed = !typingInField(e.target) || (e.target === search && search.value === "");
    if (e.key === "?" && !e.ctrlKey && !e.altKey && helpKeyAllowed && !document.querySelector(".modal.show")) {
      const help = el("posHelpModal");
      if (help) {
        e.preventDefault();
        bootstrap.Modal.getOrCreateInstance(help).show();
      }
      return;
    }
    const key = pressedKey(e);
    const action = key && actionByKey[key];
    if (!action || !SHORTCUT_ACTIONS[action]) return;
    e.preventDefault(); // e.g. stop F1 opening browser help, F3 opening find
    if (document.querySelector(".modal.show")) return; // finish the open dialog first
    if (action === "discount" && !el("pos-discount-btn")) return;
    SHORTCUT_ACTIONS[action]();
  });

  // Key hints on the buttons (the legend and the list are in the template).
  document.querySelectorAll("[data-shortcut]").forEach((node) => {
    const key = shortcutKeys[node.dataset.shortcut];
    if (!key) return;
    const kbd = document.createElement("kbd");
    kbd.className = "pos-kbd";
    kbd.textContent = key;
    node.append(kbd);
    node.title = `${node.title ? node.title + " — " : ""}Shortcut: ${key}`;
  });

  el("pos-order-detach").addEventListener("click", () => {
    meta.order = null;
    saveMeta();
    render();
  });

  // "Verify & charge" on Counter Orders: replace the cart with the order's items.
  if (settings.order) {
    const short = [];
    cart = [];
    settings.order.items.forEach((item) => {
      const product = byId.get(item.id);
      const qty = product ? Math.min(item.qty, product.stock) : 0;
      if (qty > 0) cart.push({ id: item.id, qty });
      if (qty < item.qty) short.push(product ? `${product.name} (only ${product.stock})` : "an item no longer sold");
    });
    meta = { customerId: null, discount: null, order: { id: settings.order.id, label: settings.order.label, note: settings.order.note } };
    save();
    saveMeta();
    tendered.value = "";
    history.replaceState(null, "", location.pathname);
    if (short.length) flash(`Not enough stock: ${short.join(", ")}. The cart has what is available.`);
  }

  if (settings.preselectCustomer) {
    const id = parseInt(settings.preselectCustomer, 10);
    if (customersById.has(id)) {
      meta.customerId = id;
      saveMeta();
    }
  }

  render();
})();
