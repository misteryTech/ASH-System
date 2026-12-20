/**
 * Public Shop page (templates/shop/home.html): browse, build an order, send
 * it, pay at the counter. The order lives in localStorage until it is sent;
 * the server checks every item, price and stock level again.
 */
(function () {
  "use strict";

  const KEY = "shop-order";
  const products = JSON.parse(document.getElementById("shop-products").textContent);
  const settings = JSON.parse(document.getElementById("shop-settings").textContent);
  const PAGE_SIZE = settings.pageSize || 24;
  const SHOW_PRICES = settings.showPrices !== false; // off: products carry no price
  const byId = new Map(products.map((p) => [p.id, p]));
  const el = (id) => document.getElementById(id);
  const peso = new Intl.NumberFormat("en-PH", { style: "currency", currency: "PHP" });
  const cents = (v) => Math.round(parseFloat(v || "0") * 100);
  const money = (c) => peso.format(c / 100);
  const STATUS = { in: ["In stock", "text-success"], low: ["Few left", "text-warning"], out: ["Out of stock", "text-danger"] };

  let category = "";
  let brand = "";
  let page = 1;
  let popId = null; // the item just added, animated once
  let cart = load();

  function load() {
    try {
      const saved = JSON.parse(localStorage.getItem(KEY) || "[]");
      return saved
        .filter((l) => byId.has(l.id) && byId.get(l.id).max > 0 && l.qty > 0)
        .map((l) => ({ id: l.id, qty: Math.min(l.qty, byId.get(l.id).max) }));
    } catch (e) {
      return [];
    }
  }

  function save() {
    localStorage.setItem(KEY, JSON.stringify(cart));
  }

  function qtyOf(id) {
    const line = cart.find((l) => l.id === id);
    return line ? line.qty : 0;
  }

  function setQty(id, qty) {
    const p = byId.get(id);
    qty = Math.max(0, Math.min(Math.floor(qty) || 0, p.max));
    const line = cart.find((l) => l.id === id);
    if (!qty) cart = cart.filter((l) => l.id !== id);
    else if (line) line.qty = qty;
    else cart.push({ id, qty });
    popId = id;
    save();
    renderCart();
    renderGrid();
    popId = null;
  }

  function node(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function button(cls, html, label, onClick) {
    const b = node("button", cls);
    b.type = "button";
    b.innerHTML = html;
    if (label) b.setAttribute("aria-label", label);
    b.addEventListener("click", onClick);
    return b;
  }

  // ---------- filtering and pages ----------

  function matches(p) {
    const q = el("shop-search").value.trim().toLowerCase();
    if (category && String(p.category) !== category) return false;
    if (brand && String(p.brandId) !== brand) return false;
    if (el("shop-in-stock").checked && p.status === "out") return false;
    return !q || `${p.name} ${p.brand} ${p.description}`.toLowerCase().includes(q);
  }

  function filtersChanged() {
    page = 1;
    renderGrid();
  }

  function pageNumbers(current, last) {
    // 1 … 4 5 [6] 7 8 … 20
    const set = new Set([1, last, current - 1, current, current + 1]);
    if (current <= 3) [2, 3, 4].forEach((n) => set.add(n));
    if (current >= last - 2) [last - 1, last - 2, last - 3].forEach((n) => set.add(n));
    const nums = [...set].filter((n) => n >= 1 && n <= last).sort((a, b) => a - b);
    const out = [];
    nums.forEach((n, i) => {
      if (i && n - nums[i - 1] > 1) out.push(null);
      out.push(n);
    });
    return out;
  }

  function renderPages(last) {
    const items = [];
    const item = (label, target, { active = false, disabled = false, aria = "" } = {}) => {
      const li = node("li", "page-item" + (active ? " active" : "") + (disabled ? " disabled" : ""));
      const a = node("button", "page-link");
      a.type = "button";
      a.innerHTML = label;
      if (aria) a.setAttribute("aria-label", aria);
      if (active) a.setAttribute("aria-current", "page");
      if (!disabled && !active) {
        a.addEventListener("click", () => {
          page = target;
          renderGrid();
          el("shop-grid").scrollIntoView({ behavior: "smooth", block: "start" });
        });
      }
      li.append(a);
      return li;
    };
    if (last > 1) {
      items.push(item('<i class="bi bi-chevron-left"></i>', page - 1, { disabled: page === 1, aria: "Previous page" }));
      pageNumbers(page, last).forEach((n) => items.push(n === null ? item("…", 0, { disabled: true }) : item(String(n), n, { active: n === page })));
      items.push(item('<i class="bi bi-chevron-right"></i>', page + 1, { disabled: page === last, aria: "Next page" }));
    }
    el("shop-pages").replaceChildren(...items);
  }

  // ---------- cards ----------

  function stepper(p, small) {
    const wrap = node("div", "shop-stepper" + (small ? " is-sm" : "") + (popId === p.id ? " pop" : ""));
    const minus = button("", '<i class="bi bi-dash-lg"></i>', "One less", () => setQty(p.id, qtyOf(p.id) - 1));
    const input = node("input");
    input.type = "number";
    input.min = "0";
    input.max = String(p.max);
    input.value = String(qtyOf(p.id));
    input.setAttribute("aria-label", "Quantity of " + p.name);
    input.addEventListener("change", () => setQty(p.id, parseInt(input.value, 10)));
    const plus = button("", '<i class="bi bi-plus-lg"></i>', "One more", () => setQty(p.id, qtyOf(p.id) + 1));
    plus.disabled = qtyOf(p.id) >= p.max;
    wrap.append(minus, input, plus);
    return wrap;
  }

  function card(p) {
    const col = node("div", "col-6 col-sm-4 col-xl-3");
    const c = node("div", "card shop-card" + (p.status === "out" ? " is-out" : ""));
    const img = node("div", "shop-img");
    if (p.image) {
      const i = node("img");
      i.src = p.image;
      i.alt = p.name;
      i.loading = "lazy";
      img.append(i);
      img.classList.add("has-view");
      img.addEventListener("click", () => openViewer(p));
      // A click on the button bubbles up to the picture, which opens the viewer.
      img.append(button("btn-view", '<i class="bi bi-arrows-fullscreen"></i> View', "View pictures of " + p.name, () => {}));
    } else {
      img.append(node("i", "bi bi-box-seam"));
    }
    if (p.regular) {
      const off = Math.round((1 - cents(p.price) / cents(p.regular)) * 100);
      if (off > 0) img.append(node("span", "shop-tag sale", `-${off}%`));
    }
    if (p.status === "low") img.append(node("span", "shop-tag low", "Few left"));

    const body = node("div", "card-body p-3 d-flex flex-column");
    if (p.brand) body.append(node("div", "shop-brand-name", p.brand));
    body.append(node("div", "shop-name", p.name));
    if (SHOW_PRICES) {
      const price = node("div", "mt-1");
      price.append(node("span", "shop-price", money(cents(p.price))));
      if (p.regular) price.append(node("del", "small text-muted ms-1", money(cents(p.regular))));
      if (p.unit) price.append(node("span", "small text-muted ms-1", "/ " + p.unit.toLowerCase()));
      body.append(price);
    }
    if (p.status !== "low") {
      const [label, cls] = STATUS[p.status];
      body.append(node("div", "small " + cls, label));
    }

    const actions = node("div", "mt-auto pt-2");
    if (p.status === "out") {
      const b = button("btn-add", '<i class="bi bi-slash-circle"></i> Unavailable', "", () => {});
      b.disabled = true;
      actions.append(b);
    } else if (!qtyOf(p.id)) {
      actions.append(button("btn-add", '<i class="bi bi-cart-plus"></i> Add to order', "Add " + p.name, () => setQty(p.id, 1)));
    } else {
      actions.append(stepper(p, false));
    }
    body.append(actions);
    c.append(img, body);
    col.append(c);
    return col;
  }

  function renderGrid() {
    const found = products.filter(matches);
    const last = Math.max(1, Math.ceil(found.length / PAGE_SIZE));
    page = Math.min(Math.max(page, 1), last);
    const start = (page - 1) * PAGE_SIZE;
    el("shop-grid").replaceChildren(...found.slice(start, start + PAGE_SIZE).map(card));
    el("shop-empty").classList.toggle("d-none", found.length > 0);
    el("shop-result-count").textContent = found.length
      ? `Showing ${start + 1}–${Math.min(start + PAGE_SIZE, found.length)} of ${found.length} item${found.length === 1 ? "" : "s"}`
      : "";
    renderPages(last);
  }

  // ---------- big picture viewer ----------

  let viewed = []; // the pictures of the item being viewed
  let viewedAt = 0;

  function openViewer(p) {
    viewed = p.images;
    el("viewer-name").textContent = p.name;
    el("viewer-price").textContent = SHOW_PRICES ? money(cents(p.price)) : "";
    el("viewer-image").alt = p.name;
    const several = viewed.length > 1;
    ["viewer-prev", "viewer-next", "viewer-count", "viewer-thumbs"].forEach((id) => el(id).classList.toggle("d-none", !several));
    el("viewer-thumbs").replaceChildren(...viewed.map((src, i) => {
      const b = button("", "", `Picture ${i + 1}`, () => showPicture(i));
      const img = node("img");
      img.src = src;
      img.alt = "";
      b.append(img);
      return b;
    }));
    showPicture(0);
    bootstrap.Modal.getOrCreateInstance(el("shopViewer")).show();
  }

  function showPicture(i) {
    viewedAt = (i + viewed.length) % viewed.length; // past the last one: back to the first
    el("viewer-image").src = viewed[viewedAt];
    el("viewer-count").textContent = `${viewedAt + 1} of ${viewed.length}`;
    Array.from(el("viewer-thumbs").children).forEach((b, n) => b.classList.toggle("active", n === viewedAt));
  }

  el("viewer-prev").addEventListener("click", () => showPicture(viewedAt - 1));
  el("viewer-next").addEventListener("click", () => showPicture(viewedAt + 1));
  el("shopViewer").addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") showPicture(viewedAt - 1);
    if (e.key === "ArrowRight") showPicture(viewedAt + 1);
  });
  let touchX = null; // swipe on phones
  el("viewer-stage").addEventListener("touchstart", (e) => {
    touchX = e.touches.length === 1 ? e.touches[0].clientX : null;
  }, { passive: true });
  el("viewer-stage").addEventListener("touchend", (e) => {
    if (touchX === null) return;
    const moved = e.changedTouches[0].clientX - touchX;
    touchX = null;
    if (Math.abs(moved) > 40) showPicture(viewedAt + (moved < 0 ? 1 : -1));
  });

  // ---------- order panel ----------

  function renderCart() {
    const lines = cart.map((l) => {
      const p = byId.get(l.id);
      const row = node("div", "shop-line");
      const top = node("div", "d-flex justify-content-between gap-2");
      top.append(node("span", "fw-semibold small", p.name));
      if (SHOW_PRICES) top.append(node("span", "small fw-semibold text-nowrap", money(cents(p.price) * l.qty)));
      const bottom = node("div", "d-flex justify-content-between align-items-center mt-1");
      bottom.append(node("span", "small text-muted", SHOW_PRICES ? money(cents(p.price)) + " each" : ""));
      const right = node("div", "d-flex align-items-center gap-2");
      right.append(stepper(p, true));
      right.append(button("btn btn-sm btn-link text-danger p-0", '<i class="bi bi-trash"></i>', "Remove " + p.name, () => setQty(p.id, 0)));
      bottom.append(right);
      row.append(top, bottom);
      return row;
    });
    el("shop-cart-lines").replaceChildren(...lines);
    const units = cart.reduce((s, l) => s + l.qty, 0);
    if (SHOW_PRICES) {
      const total = money(cart.reduce((s, l) => s + cents(byId.get(l.id).price) * l.qty, 0));
      el("shop-total").textContent = total;
      el("shop-bar-total").textContent = total;
    }
    el("shop-cart-empty").classList.toggle("d-none", cart.length > 0);
    el("shop-submit").disabled = cart.length === 0;
    const count = el("shop-cart-count");
    count.textContent = String(units);
    count.classList.toggle("d-none", units === 0);
    const itemsText = units ? `${units} item${units === 1 ? "" : "s"}` : "No items yet";
    el("shop-panel-count").textContent = units ? itemsText : "0 items";
    el("shop-bar-count").textContent = itemsText;
    el("shop-cart-field").value = JSON.stringify(cart);
  }

  // ---------- events ----------

  // A brand tile toggles its brand; a banner button always selects it.
  function chooseBrand(id, keep) {
    brand = brand === id && !keep ? "" : id;
    document.querySelectorAll(".shop-brand-tile").forEach((t) => t.classList.toggle("active", t.dataset.brand === brand));
    const clear = el("shop-brand-clear");
    if (clear) clear.classList.toggle("d-none", !brand);
    filtersChanged();
  }

  el("shop-search").addEventListener("input", filtersChanged);
  el("shop-in-stock").addEventListener("change", filtersChanged);
  el("shop-cats").addEventListener("click", (e) => {
    const b = e.target.closest("[data-category]");
    if (!b) return;
    category = b.dataset.category;
    el("shop-cats").querySelectorAll("[data-category]").forEach((x) => {
      x.classList.toggle("btn-primary", x === b);
      x.classList.toggle("btn-outline-primary", x !== b);
    });
    filtersChanged();
  });
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-brand]");
    if (!b) return;
    chooseBrand(b.dataset.brand, b.classList.contains("btn-banner"));
    if (b.classList.contains("btn-banner")) el("shop-grid").scrollIntoView({ behavior: "smooth", block: "start" });
  });
  const clearBrand = el("shop-brand-clear");
  if (clearBrand) clearBrand.addEventListener("click", () => chooseBrand(""));

  el("shop-order-form").addEventListener("submit", (e) => {
    if (!cart.length) {
      e.preventDefault();
      return;
    }
    el("shop-cart-field").value = JSON.stringify(cart);
    el("shop-submit").disabled = true;
    el("shop-submit").textContent = "Sending…";
  });

  renderCart();
  renderGrid();
})();
