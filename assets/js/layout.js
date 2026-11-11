/**
 * Shared behaviour for every logged-in page (templates/layouts/app.html):
 * requires a login, shows the user in the header, hides staff-only items
 * ([data-staff-only]) from applicants and admin-only items ([data-admin-only])
 * from everyone but admins, shows [data-roles="hr admin"] items only to the
 * listed roles, and wires Sign Out.
 * Page scripts can call Layout.renderUser(user) after loading fresh data.
 */
(function () {
  "use strict";

  const current = Api.requireLogin();
  if (!current) return;

  function initialsOf(user) {
    const first = user.first_name || "";
    const last = user.last_name || "";
    return ((first.charAt(0) + last.charAt(0)) || (user.email || "?").charAt(0)).toUpperCase();
  }

  /** Show the user's profile picture in `element`, or their initials if they have none. */
  function fillAvatar(element, user) {
    if (user.profile_picture_url) {
      const img = document.createElement("img");
      img.src = user.profile_picture_url;
      img.alt = "";
      img.addEventListener("error", () => {
        element.classList.remove("has-picture");
        element.textContent = initialsOf(user);
      });
      element.replaceChildren(img);
      element.classList.add("has-picture");
    } else {
      element.classList.remove("has-picture");
      element.textContent = initialsOf(user);
    }
  }

  /** The fields kept in the stored session (so other pages can show name, role and picture). */
  function sessionUser(user) {
    const { id, email, first_name, last_name, role } = user;
    return {
      id, email, first_name, last_name, role,
      position: user.position || null, // staff job title, e.g. {name: "CEO"}
      profile_picture_url: user.profile_picture_url || null,
    };
  }

  function renderUser(user) {
    const first = user.first_name || "";
    const last = user.last_name || "";
    const values = {
      full_name: [first, user.middle_name, last].filter(Boolean).join(" ") || user.email,
      short_name: first ? `${first.charAt(0)}. ${last}` : user.email,
      // A staff job title (e.g. "CEO") reads better than the access level.
      role_label: user.position ? user.position.name : Api.ROLE_LABELS[user.role] || user.role,
    };
    document.querySelectorAll("#header [data-bind]").forEach((el) => {
      if (el.dataset.bind === "initials") fillAvatar(el, user);
      else if (el.dataset.bind in values) el.textContent = values[el.dataset.bind];
    });
    document.querySelectorAll("[data-staff-only]").forEach((el) => {
      el.classList.toggle("d-none", user.role === "applicant");
    });
    document.querySelectorAll("[data-admin-only]").forEach((el) => {
      el.classList.toggle("d-none", user.role !== "admin");
    });
    // data-roles="hr admin": visible only to the listed roles.
    document.querySelectorAll("[data-roles]").forEach((el) => {
      el.classList.toggle("d-none", !el.dataset.roles.split(/\s+/).includes(user.role));
    });
  }

  document.getElementById("signOutLink").addEventListener("click", (event) => {
    event.preventDefault();
    Api.logout();
  });

  if (current.user) renderUser(current.user);

  window.Layout = { renderUser, fillAvatar, sessionUser, initialsOf };
})();
