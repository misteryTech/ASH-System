/**
 * Top performers carousel on the applicants' Home page, above "Recently Hired":
 * one portrait banner per active top performer (GET /api/recognition/top-performers/live/).
 * Stays hidden when there are none.
 */
(function () {
  "use strict";

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function slide(item, index) {
    const wrap = el("div", `carousel-item${index === 0 ? " active" : ""}`);
    const card = el("div", "top-performer-slide");
    const portrait = el("div", "top-performer-portrait");
    if (item.image_url) {
      const img = el("img");
      img.src = item.image_url;
      img.alt = `${item.name}, ${item.title}`;
      img.loading = index === 0 ? "eager" : "lazy";
      img.addEventListener("error", () => portrait.replaceChildren(el("span", "top-performer-initials", item.initials)));
      portrait.append(img);
    } else {
      portrait.append(el("span", "top-performer-initials", item.initials));
    }
    const ribbon = el("div", "top-performer-ribbon");
    const trophy = el("i", "bi bi-trophy-fill me-1");
    trophy.setAttribute("aria-hidden", "true");
    ribbon.append(trophy, item.title);
    portrait.append(ribbon);

    const caption = el("div", "top-performer-caption");
    caption.append(el("div", "top-performer-name", item.name));
    if (item.period) caption.append(el("div", "top-performer-period", item.period));
    if (item.message) caption.append(el("div", "top-performer-message", item.message));
    card.append(portrait, caption);
    wrap.append(card);
    return wrap;
  }

  async function render(container) {
    if (!container) return;
    const { ok, data } = await Api.request("/recognition/top-performers/live/", { auth: true });
    if (!ok || !data.length) {
      container.classList.add("d-none");
      return;
    }
    const id = "topPerformersCarousel";
    const card = el("div", "card top-performers-card");
    const body = el("div", "card-body pb-3");
    const title = el("h5", "card-title");
    title.append("Top Performers ", el("span", "", "| Congratulations!"));
    body.append(title);

    const carousel = el("div", "carousel slide carousel-fade");
    carousel.id = id;
    carousel.setAttribute("data-bs-ride", data.length > 1 ? "carousel" : "false");
    carousel.setAttribute("data-bs-interval", "5000");
    carousel.setAttribute("aria-label", "Top performers");
    const inner = el("div", "carousel-inner");
    inner.append(...data.map(slide));
    carousel.append(inner);

    if (data.length > 1) {
      const indicators = el("div", "carousel-indicators top-performer-indicators");
      data.forEach((item, index) => {
        const dot = el("button");
        dot.type = "button";
        dot.setAttribute("data-bs-target", `#${id}`);
        dot.setAttribute("data-bs-slide-to", String(index));
        dot.setAttribute("aria-label", `${item.name}`);
        if (index === 0) {
          dot.className = "active";
          dot.setAttribute("aria-current", "true");
        }
        indicators.append(dot);
      });
      carousel.append(indicators);
      [["prev", "Previous"], ["next", "Next"]].forEach(([dir, label]) => {
        const button = el("button", `carousel-control-${dir}`);
        button.type = "button";
        button.setAttribute("data-bs-target", `#${id}`);
        button.setAttribute("data-bs-slide", dir);
        const iconSpan = el("span", `carousel-control-${dir}-icon`);
        iconSpan.setAttribute("aria-hidden", "true");
        button.append(iconSpan, el("span", "visually-hidden", label));
        carousel.append(button);
      });
    }
    body.append(carousel);
    card.append(body);
    container.replaceChildren(card);
    container.classList.remove("d-none");
    if (data.length > 1) bootstrap.Carousel.getOrCreateInstance(carousel, { interval: 5000, ride: "carousel", pause: "hover" });
  }

  window.TopPerformersCarousel = { render };
})();
