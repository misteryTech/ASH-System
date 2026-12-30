/**
 * Click a variation's picture to change it (templates/inventory/
 * _variation_picture.html). The file is saved right away. Pages that show the
 * picture elsewhere too (data-picture-reload) are reloaded.
 */
(function () {
  "use strict";

  document.addEventListener("change", (e) => {
    const input = e.target.closest("[data-variation-picture]");
    if (!input || !input.files[0]) return;
    const box = input.closest(".var-pic");
    const body = new FormData();
    body.append("image", input.files[0]);
    box.classList.add("saving");
    fetch(input.dataset.variationPicture, {
      method: "POST",
      body,
      headers: { "X-CSRFToken": document.querySelector('input[name="csrfmiddlewaretoken"]').value, "X-Requested-With": "XMLHttpRequest" },
      credentials: "same-origin",
    })
      .then((resp) => resp.json().then((data) => ({ ok: resp.ok, data })))
      .then(({ ok, data }) => {
        if (!ok) {
          window.appAlert(data.error || "Could not save the picture.");
          return;
        }
        if (box.closest("[data-picture-reload]")) {
          window.location.reload();
          return;
        }
        const img = box.querySelector("img");
        img.src = data.url;
        img.classList.remove("d-none");
        // The pop-up's large picture is the first variation's.
        const list = box.closest(".modal");
        const main = list && list.querySelector("[data-main-picture]");
        if (main) main.src = list.querySelector(".var-pic img:not(.d-none)").src;
      })
      .catch(() => window.appAlert("Could not save the picture. Check the connection and try again."))
      .finally(() => {
        box.classList.remove("saving");
        input.value = "";
      });
  });
})();
