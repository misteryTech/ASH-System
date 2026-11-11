/**
 * Applicant Home (/home/): announcements banner (or a welcome card when
 * nothing is live) beside the "Recently Hired" list (latest 5), and below
 * that, for hired teachers, their teaching account card (my_teaching.js).
 * layout.js handles login and the header.
 */
(function () {
  "use strict";

  const current = Api.session.get();
  if (!current || !current.access) return; // layout.js is redirecting to login
  const user = current.user || {};
  if (user.role !== "applicant") {
    window.location.replace(Api.homeFor(user.role));
    return;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  // ------------------------------------------------------------ banner / welcome

  async function loadBanner() {
    const { ok, status, data } = await Api.request("/announcements/live/", { auth: true });
    if (status === 401) {
      Api.session.clear();
      Api.goToLogin("expired", "/home/");
      return;
    }
    const hasSlides = ok && data.length > 0;
    if (hasSlides) AnnouncementBanner.render(document.getElementById("announcementBanner"), data);
    document.getElementById("welcomeCard").classList.toggle("d-none", hasSlides);
  }

  if (user.first_name) document.getElementById("welcomeName").textContent = `, ${user.first_name}`;

  // ------------------------------------------------------------ recently hired

  function formatMonth(value) {
    return new Date(value).toLocaleDateString(undefined, { month: "short", year: "numeric" });
  }

  // Only the latest few, so the card stays compact (the teaching account card sits below it).
  const HIRED_LIMIT = 5;

  async function loadHired() {
    const list = document.getElementById("hiredList");
    const { ok, data } = await Api.request("/onboarding/hired/", { auth: true });
    list.replaceChildren();
    if (!ok) {
      list.append(el("li", "text-muted small", "The list isn't available right now."));
      return;
    }
    if (!data.length) {
      list.append(el("li", "text-muted small", "No one has been hired yet. You could be the first!"));
      return;
    }
    data.slice(0, HIRED_LIMIT).forEach((person) => {
      const item = el("li", "hired-item");
      const avatar = el("span", "profile-avatar profile-avatar-sm rounded-circle");
      avatar.setAttribute("aria-hidden", "true");
      if (person.profile_picture_url) {
        const img = el("img");
        img.src = person.profile_picture_url;
        img.alt = "";
        img.loading = "lazy";
        img.addEventListener("error", () => (avatar.textContent = person.initials));
        avatar.append(img);
      } else {
        avatar.textContent = person.initials;
      }
      const text = el("div", "flex-grow-1");
      text.append(el("div", "fw-semibold", person.name));
      text.append(el("div", "small text-muted", `Hired ${formatMonth(person.hired_at)}`));
      const icon = el("i", "bi bi-patch-check-fill text-success");
      icon.setAttribute("aria-hidden", "true");
      item.append(avatar, text, icon);
      list.append(item);
    });
  }

  loadBanner();
  loadHired();
  // Hired teachers: their teacher name and ESL type, with the password warning.
  MyTeaching.render(document.getElementById("myTeaching"), { compact: true });
  // Top performers carousel (above Recently Hired).
  TopPerformersCarousel.render(document.getElementById("topPerformers"));
})();
