/** Image slots (templates/inventory/_image_slot.html): preview a file as soon as it is chosen. */
document.querySelectorAll('.image-slot input[type="file"]').forEach(function (input) {
  input.addEventListener("change", function () {
    const box = input.closest(".image-slot");
    const preview = box.querySelector(".slot-preview");
    const placeholder = box.querySelector(".slot-placeholder");
    const file = input.files && input.files[0];
    if (!file) return;
    preview.src = URL.createObjectURL(file);
    preview.classList.remove("d-none");
    placeholder.classList.add("d-none");
    const remove = box.querySelector('input[type="checkbox"]');
    if (remove) remove.checked = false;
  });
});
