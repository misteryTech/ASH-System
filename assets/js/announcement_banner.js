/**
 * Announcements banner (Bootstrap 5 carousel). Used by My Profile (what
 * applicants see) and by the "Preview banner" on /announcements/, so the
 * preview matches exactly.
 *
 * AnnouncementBanner.render(container, items, { id }) where items come from
 * GET /api/announcements/live/. Hides the container when there are none.
 * All staff-entered text is inserted with textContent (never as HTML).
 */
(function () {
  "use strict";

  const INTERVAL_MS = 5000;
  const SAFE_LINK = /^https?:\/\//i;

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }

  function control(direction, targetId) {
    const button = el("button", `carousel-control-${direction}`);
    button.type = "button";
    button.dataset.bsTarget = `#${targetId}`;
    button.dataset.bsSlide = direction;
    const icon = el("span", `carousel-control-${direction}-icon`);
    icon.setAttribute("aria-hidden", "true");
    button.append(icon, el("span", "visually-hidden", direction === "prev" ? "Previous" : "Next"));
    return button;
  }

  function slide(item, index) {
    const slideEl = el("div", `carousel-item${index === 0 ? " active" : ""}`);
    const img = el("img", "announcement-img");
    img.src = item.image_url;
    img.alt = item.alt_text || "";
    img.decoding = "async";
    if (index === 0) img.setAttribute("fetchpriority", "high");
    else img.loading = "lazy";

    const overlay = el("div", "announcement-overlay");
    overlay.append(el("h2", "announcement-title", item.title));
    if (item.caption) overlay.append(el("p", "announcement-caption", item.caption));
    if (item.link_url && SAFE_LINK.test(item.link_url)) {
      const link = el("a", "btn btn-light btn-sm announcement-link", "Learn more");
      link.href = item.link_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.append(el("i", "bi bi-box-arrow-up-right ms-1"));
      link.querySelector("i").setAttribute("aria-hidden", "true");
      overlay.append(link);
    }
    slideEl.append(img, overlay);
    return slideEl;
  }

  function render(container, items, options = {}) {
    const existing = container.querySelector(".carousel");
    if (existing && window.bootstrap) bootstrap.Carousel.getInstance(existing)?.dispose();
    container.replaceChildren();

    if (!items || !items.length) {
      container.classList.add("d-none");
      return null;
    }

    const id = options.id || "announcementCarousel";
    const several = items.length > 1;
    const carousel = el("div", `carousel slide announcement-carousel${several ? " has-controls" : ""}`);
    carousel.id = id;
    carousel.setAttribute("aria-roledescription", "carousel");

    if (several) {
      const indicators = el("div", "carousel-indicators");
      items.forEach((item, index) => {
        const dot = el("button", index === 0 ? "active" : "");
        dot.type = "button";
        dot.dataset.bsTarget = `#${id}`;
        dot.dataset.bsSlideTo = String(index);
        dot.setAttribute("aria-label", `Slide ${index + 1}: ${item.title}`);
        if (index === 0) dot.setAttribute("aria-current", "true");
        indicators.append(dot);
      });
      carousel.append(indicators);
    }

    const inner = el("div", "carousel-inner");
    items.forEach((item, index) => inner.append(slide(item, index)));
    carousel.append(inner);
    if (several) carousel.append(control("prev", id), control("next", id));

    container.append(carousel);
    container.classList.remove("d-none");

    // Start fetching the next slide's image just before it slides in.
    carousel.addEventListener("slide.bs.carousel", (event) => {
      const img = event.relatedTarget && event.relatedTarget.querySelector("img");
      if (img) img.loading = "eager";
    });

    const reducedMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const autoplay = several && !reducedMotion;
    if (window.bootstrap) {
      new bootstrap.Carousel(carousel, {
        interval: autoplay ? INTERVAL_MS : false,
        ride: autoplay ? "carousel" : false,
        pause: "hover",
        touch: true,
        wrap: true,
      });
    }
    return carousel;
  }

  window.AnnouncementBanner = { render };
})();
