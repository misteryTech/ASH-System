/**
 * Resources (/resources/?category=<slug>): one category's published items in
 * its layout (articles, FAQ accordion or video grid), with search. Everyone.
 */
(function () {
  "use strict";

  const session = Api.session.get();
  if (!session || !session.access) return; // layout.js is redirecting to login
  const { el, body, video, attachment } = ResourceFormat;

  const content = document.getElementById("resourceContent");
  const search = document.getElementById("resourceSearch");
  let category = null;
  let items = [];

  function articles(rows) {
    return rows.map((item) => {
      const card = el("article", "resource-article");
      card.append(el("h6", "resource-title", item.title));
      const media = video(item);
      if (media) card.append(media);
      card.append(body(item.body));
      const file = attachment(item);
      if (file) card.append(file);
      card.append(el("div", "small text-muted mt-2", `Updated ${new Date(item.updated_at).toLocaleDateString()}`));
      return card;
    });
  }

  function faq(rows) {
    const accordion = el("div", "accordion resource-faq");
    accordion.id = "resourceFaq";
    rows.forEach((item, index) => {
      const entry = el("div", "accordion-item");
      const header = el("h2", "accordion-header");
      const button = el("button", `accordion-button${index ? " collapsed" : ""}`, item.title);
      button.type = "button";
      button.setAttribute("data-bs-toggle", "collapse");
      button.setAttribute("data-bs-target", `#faq-${item.id}`);
      button.setAttribute("aria-expanded", index ? "false" : "true");
      button.setAttribute("aria-controls", `faq-${item.id}`);
      header.append(button);
      const panel = el("div", `accordion-collapse collapse${index ? "" : " show"}`);
      panel.id = `faq-${item.id}`;
      panel.setAttribute("data-bs-parent", "#resourceFaq");
      const inner = el("div", "accordion-body");
      inner.append(body(item.body));
      const media = video(item);
      if (media) inner.append(media);
      const file = attachment(item);
      if (file) inner.append(file);
      panel.append(inner);
      entry.append(header, panel);
      accordion.append(entry);
    });
    return [accordion];
  }

  function videos(rows) {
    const grid = el("div", "row g-4");
    rows.forEach((item) => {
      const col = el("div", "col-lg-6");
      const card = el("div", "resource-video-card h-100");
      const media = video(item);
      if (media) card.append(media);
      else card.append(el("div", "resource-video-missing", "No video yet"));
      const text = el("div", "p-3");
      text.append(el("h6", "resource-title mb-1", item.title), body(item.body));
      const file = attachment(item);
      if (file) text.append(file);
      card.append(text);
      col.append(card);
      grid.append(col);
    });
    return [grid];
  }

  function render() {
    const query = search.value.trim().toLowerCase();
    const rows = items.filter((i) => !query || `${i.title} ${i.body}`.toLowerCase().includes(query));
    if (!rows.length) {
      content.replaceChildren(el("p", "small text-muted mb-0", query ? "Nothing matches your search." : "Nothing here yet."));
      return;
    }
    const layout = category ? category.layout : "articles";
    content.replaceChildren(...(layout === "faq" ? faq(rows) : layout === "videos" ? videos(rows) : articles(rows)));
  }

  async function load() {
    const categories = await Api.request("/resources/categories/", { auth: true });
    if (categories.status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", window.location.pathname + window.location.search);
      return;
    }
    const list = categories.ok ? categories.data : [];
    const wanted = new URLSearchParams(window.location.search).get("category");
    category = list.find((c) => c.slug === wanted) || list[0] || null;
    if (!category) {
      document.getElementById("resourceTitle").textContent = "Resources";
      document.getElementById("resourceCrumb").textContent = "Nothing yet";
      content.replaceChildren(el("p", "small text-muted mb-0", "Nothing has been published yet."));
      return;
    }
    document.title = `${category.name} | Cleveroaks`;
    document.getElementById("resourceTitle").textContent = category.name;
    document.getElementById("resourceCrumb").textContent = category.name;
    document.getElementById("resourceDescription").textContent = category.description || "";
    const result = await Api.request(`/resources/items/?category=${encodeURIComponent(category.slug)}`, { auth: true });
    items = result.ok ? result.data : [];
    render();
  }

  let timer = null;
  search.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(render, 200);
  });

  load();
})();
