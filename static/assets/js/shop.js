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
  const entries = groupVariations(JSON.parse(document.getElementById("shop-main-products").textContent));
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

  /** One entry per card: a single item, or a main product with its variations. */
  function groupVariations(mainProducts) {
    const groups = new Map();
    const list = [];
    products.forEach((p) => {
      if (p.group && groups.has(p.group)) {
        groups.get(p.group).items.push(p);
        return;
      }
      const entry = { items: [p], group: p.group };
      if (p.group) groups.set(p.group, entry);
      list.push(entry);
    });
    list.forEach((entry) => {
      const { items } = entry;
      if (items.length === 1) { // also a product with only one variation for sale
        Object.assign(entry, { name: items[0].name, images: items[0].images, status: items[0].status });
        return;
      }
      const main = mainProducts[entry.group];
      entry.name = main.name;
      // Without main images, the variations' own photos.
      entry.images = main.images.length ? main.images : items.map((p) => p.image).filter(Boolean);
      entry.status = ["in", "low"].find((s) => items.some((p) => p.status === s)) || "out";
    });
    return list;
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
    renderActions();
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

  function addButton(p) {
    if (p.status === "out") {
      const b = button("btn-add", '<i class="bi bi-slash-circle"></i> Unavailable', "", () => {});
      b.disabled = true;
      return b;
    }
    if (qtyOf(p.id)) return stepper(p, false);
    return button("btn-add", '<i class="bi bi-cart-plus"></i> Add to order', "Add " + p.name, () => setQty(p.id, 1));
  }

  /** "₱90.00 – ₱150.00" of several variations, or the price of one item. */
  function priceLine(items) {
    const line = node("div");
    const prices = items.map((p) => cents(p.price));
    const low = Math.min(...prices);
    const high = Math.max(...prices);
    line.append(node("span", "shop-price", low === high ? money(low) : `${money(low)} – ${money(high)}`));
    if (items.length === 1) {
      const [p] = items;
      if (p.regular) line.append(node("del", "small text-muted ms-1", money(cents(p.regular))));
      if (p.unit) line.append(node("span", "small text-muted ms-1", "/ " + p.unit.toLowerCase()));
    }
    return line;
  }

  function card(entry) {
    const { items, name, images, status } = entry;
    const [p] = items;
    const several = items.length > 1;
    const col = node("div", "col-6 col-sm-4 col-xl-3");
    const c = node("div", "card shop-card" + (status === "out" ? " is-out" : ""));
    const img = node("div", "shop-img");
    if (images.length) {
      const i = node("img");
      i.src = images[0];
      i.alt = name;
      i.loading = "lazy";
      img.append(i);
    } else {
      img.append(node("i", "bi bi-box-seam"));
    }
    img.addEventListener("click", () => openViewer(entry));
    // A click on the button bubbles up to the picture, which opens the window.
    img.append(button("btn-view", '<i class="bi bi-arrows-fullscreen"></i> View', "View " + name, () => {}));
    if (several) {
      if (items.some((v) => v.regular)) img.append(node("span", "shop-tag sale", "Sale"));
    } else if (p.regular) {
      const off = Math.round((1 - cents(p.price) / cents(p.regular)) * 100);
      if (off > 0) img.append(node("span", "shop-tag sale", `-${off}%`));
    }
    if (status === "low") img.append(node("span", "shop-tag low", "Few left"));

    const body = node("div", "card-body p-3 d-flex flex-column");
    if (p.brand) body.append(node("div", "shop-brand-name", p.brand));
    body.append(node("div", "shop-name", name));
    if (several) body.append(node("div", "small text-primary fw-semibold", `${items.length} variations`));
    if (SHOW_PRICES) {
      const price = priceLine(items);
      price.classList.add("mt-1");
      body.append(price);
    }
    if (status !== "low") {
      const [label, cls] = STATUS[status];
      body.append(node("div", "small " + cls, label));
    }

    const actions = node("div", "mt-auto pt-2");
    if (several && status !== "out") {
      const ordered = items.reduce((sum, v) => sum + qtyOf(v.id), 0);
      if (ordered) actions.append(node("div", "small text-success fw-semibold mb-1", `${ordered} in your order`));
      actions.append(button("btn-add", '<i class="bi bi-ui-checks-grid"></i> Choose', "Choose a variation of " + name, () => openViewer(entry)));
    } else {
      actions.append(addButton(p));
    }
    body.append(actions);
    c.append(img, body);
    col.append(c);
    return col;
  }

  function renderGrid() {
    const found = entries.filter((entry) => entry.items.some(matches));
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

  // ---------- product window ----------

  let viewing = null; // the card whose window is open
  let chosen = null; // the item shown in it; null = the main product
  let viewed = []; // its pictures
  let viewedAt = 0;

  function openViewer(entry) {
    viewing = entry;
    choose(entry.items.length > 1 ? null : entry.items[0]); // the main product comes first
    el("viewer-body").scrollTop = 0;
    bootstrap.Modal.getOrCreateInstance(el("shopViewer")).show();
  }

  function variationButton(item, label, image, note) {
    const b = button(item === chosen ? "active" : "", "", "", () => {
      choose(item);
      el("viewer-variation-list").querySelector(".active").focus({ preventScroll: true });
    });
    b.setAttribute("aria-pressed", String(item === chosen));
    if (image) {
      const img = node("img");
      img.src = image;
      img.alt = "";
      b.append(img);
    } else {
      b.append(node("i", "bi bi-box-seam"));
    }
    const text = node("span");
    text.append(node("span", "fw-semibold d-block", label));
    if (note) text.append(node("span", "small text-muted", note));
    b.append(text);
    return b;
  }

  function choose(item) {
    chosen = item;
    const { items, name } = viewing;
    const shown = item ? [item] : items;
    const several = items.length > 1;
    el("viewer-name").textContent = item && several ? `${name} – ${item.label}` : name;

    const [label, cls] = STATUS[item ? item.status : viewing.status];
    const status = node("div", "small fw-semibold " + cls, label);
    el("viewer-summary").replaceChildren(...(SHOW_PRICES ? [priceLine(shown)] : []), status);

    el("viewer-variations").classList.toggle("d-none", !several);
    el("viewer-variation-list").replaceChildren(...(several ? [
      variationButton(null, "Main product", viewing.images[0], ""),
      ...items.map((v) => variationButton(v, v.label, v.image, [SHOW_PRICES ? money(cents(v.price)) : "", STATUS[v.status][0]].filter(Boolean).join(" · "))),
    ] : []));

    // The main product shows what is the same for all its variations.
    const about = shown.every((v) => v.about === shown[0].about) ? shown[0].about : "";
    el("viewer-about-text").textContent = about;
    el("viewer-about").classList.toggle("d-none", !about);
    const same = ([key, value]) => shown.every((v) => v.details.some(([k, x]) => k === key && x === value));
    const rows = shown[0].details.filter(same).map(([key, value]) => {
      const row = node("tr");
      const head = node("th", "", key);
      head.scope = "row";
      row.append(head, node("td", "", value));
      return row;
    });
    el("viewer-detail-rows").replaceChildren(...rows);
    el("viewer-details").classList.toggle("d-none", !rows.length);

    renderActions();
    setPictures(item ? item.images : viewing.images, item ? item.name : name);
  }

  function renderActions() {
    if (!viewing) return;
    const box = el("viewer-actions");
    const hadFocus = box.contains(document.activeElement);
    box.replaceChildren(chosen ? addButton(chosen) : node("div", "small text-muted", viewing.status === "out" ? "" : "Choose a variation above to add it to your order."));
    const next = [...box.querySelectorAll("button:not(:disabled)")].pop();
    if (hadFocus && next) next.focus({ preventScroll: true });
  }

  function setPictures(images, alt) {
    viewed = images;
    el("viewer-image").alt = alt;
    el("viewer-image").classList.toggle("d-none", !viewed.length);
    el("viewer-no-image").classList.toggle("d-none", viewed.length > 0);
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
  }

  function showPicture(i) {
    if (!viewed.length) return;
    viewedAt = (i + viewed.length) % viewed.length; // past the last one: back to the first
    el("viewer-image").src = viewed[viewedAt];
    el("viewer-count").textContent = `${viewedAt + 1} of ${viewed.length}`;
    Array.from(el("viewer-thumbs").children).forEach((b, n) => b.classList.toggle("active", n === viewedAt));
  }

  el("viewer-prev").addEventListener("click", () => showPicture(viewedAt - 1));
  el("viewer-next").addEventListener("click", () => showPicture(viewedAt + 1));
  el("shopViewer").addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT") return; // typing a quantity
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
