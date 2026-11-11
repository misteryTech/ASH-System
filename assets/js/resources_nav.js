/**
 * Sidebar "Resources" dropdown, for everyone: one link per category staff
 * created (Center Policy, FAQ, Tutorial Videos, ...), from
 * GET /api/resources/categories/. Applicants only get categories that have
 * something for them to read; the dropdown stays hidden if there are none.
 */
(function () {
  "use strict";

  const item = document.getElementById("resourcesNavItem");
  const list = document.getElementById("resources-nav");
  if (!item || !list) return;
  const session = Api.session.get();
  if (!session || !session.access) return;

  (async () => {
    const { ok, data } = await Api.request("/resources/categories/", { auth: true });
    if (!ok || !data.length) return;
    const params = new URLSearchParams(window.location.search);
    const onPage = window.location.pathname === "/resources/";
    const current = params.get("category") || (onPage && data[0] ? data[0].slug : "");
    list.replaceChildren(...data.map((category) => {
      const li = document.createElement("li");
      const link = document.createElement("a");
      link.href = `/resources/?category=${encodeURIComponent(category.slug)}`;
      if (onPage && category.slug === current) link.className = "active";
      const icon = document.createElement("i");
      icon.className = `bi ${/^bi-[a-z0-9-]+$/.test(category.icon) ? category.icon : "bi-journal-text"}`;
      icon.setAttribute("aria-hidden", "true");
      const label = document.createElement("span");
      label.textContent = category.name;
      link.append(icon, label);
      li.append(link);
      return li;
    }));
    item.classList.remove("d-none");
  })();
})();
