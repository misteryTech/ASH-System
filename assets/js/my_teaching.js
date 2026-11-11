/**
 * The applicant's own teaching account(s), on Home and My Profile:
 * only the teacher name and ESL type (GET /api/onboarding/me/teaching-accounts/),
 * with a warning not to change the platform password because it is monitored.
 * Usernames and passwords are never sent to applicants.
 *
 *   MyTeaching.render(container, { compact })   // stays hidden until an account exists
 */
(function () {
  "use strict";

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function icon(name) {
    const i = el("i", `bi ${name}`);
    i.setAttribute("aria-hidden", "true");
    return i;
  }

  function joinNames(names) {
    if (names.length <= 1) return names.join("");
    return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
  }

  async function render(container, options = {}) {
    const compact = Boolean(options.compact); // narrow column (Home): smaller text
    if (!container) return;
    const { ok, data } = await Api.request("/onboarding/me/teaching-accounts/", { auth: true });
    if (!ok || !data.length) {
      container.classList.add("d-none");
      return;
    }

    const card = el("div", "card my-teaching-card mb-4");
    const body = el("div", "card-body pb-3");
    body.append(el("h5", "card-title pb-1", data.length > 1 ? "My Teaching Accounts" : "My Teaching Account"));

    const list = el("ul", "list-unstyled mb-3");
    data.forEach((account) => {
      const item = el("li", "d-flex flex-wrap align-items-center gap-2 mb-2");
      item.append(
        el("span", `badge bg-primary fw-semibold${compact ? "" : " fs-6"}`, account.esl_type),
        el("span", `fw-semibold text-dark${compact ? "" : " fs-5"}`, account.teacher_name)
      );
      if (account.launched_on) {
        const day = new Date(`${account.launched_on}T00:00:00`).toLocaleDateString(undefined, {
          month: "short", day: "numeric", year: "numeric",
        });
        item.append(el("span", "small text-muted", `Launched ${day}`));
      }
      list.append(item);
    });
    body.append(list);

    const platforms = joinNames([...new Set(data.map((a) => a.esl_type))]);
    const alert = el("div", `alert alert-warning d-flex align-items-start gap-2 mb-0${compact ? " small p-2" : ""}`);
    alert.setAttribute("role", "alert");
    const text = el("div");
    text.append(
      el("strong", "", `Do not change the password of your ${platforms} account${data.length > 1 ? "s" : ""}.`),
      " The account registered for you is monitored by Cleveroaks. If you can't log in or need a new password, contact HR instead of changing it yourself."
    );
    alert.append(icon("bi-shield-exclamation fs-5"), text);
    body.append(alert);

    card.append(body);
    container.replaceChildren(card);
    container.classList.remove("d-none");
  }

  window.MyTeaching = { render };
})();
