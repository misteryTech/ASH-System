from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.safestring import mark_safe

from apps.accounts.decorators import admin_required

from . import qr
from .forms import (
    QueueVideoForm, QueueVideoSoundForm, ShopBannerForm, ShopBrandForm, ShopPageForm, ShopPaymentOptionForm, ShopPricesForm,
    BackupSettingsForm, ShopQRForm, StoreSettingsForm,
)
from .models import QueueVideo, ShopBanner, ShopBrand, ShopPaymentOption, StoreSettings
from .shop_link import detected_urls, shop_url


@admin_required
def store_settings_view(request):
    settings_obj = StoreSettings.load()
    if request.method == "POST":
        form = StoreSettingsForm(request.POST, request.FILES, instance=settings_obj)
        if form.is_valid():
            form.instance.updated_by = request.user
            form.save()
            messages.success(request, "Store settings saved.")
            return redirect("store:settings")
        messages.error(request, "Please correct the errors below.")
    else:
        form = StoreSettingsForm(instance=settings_obj)
    return render(request, "store/settings.html", {"form": form, "settings_obj": settings_obj})


# ---------- Shop page (public front page) ----------


def _delete_file(field_file):
    if field_file:
        field_file.storage.delete(field_file.name)


@admin_required
def shop_page_view(request):
    """What the public Shop page shows: banners, brands, prices and items per page."""
    settings_obj = StoreSettings.load()
    size_form = ShopPageForm(instance=settings_obj)
    brand_form = ShopBrandForm()
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "size":
            size_form = ShopPageForm(request.POST, instance=settings_obj)
            if size_form.is_valid():
                size_form.instance.updated_by = request.user
                size_form.save()
                messages.success(request, "Items per page saved.")
                return redirect("store:shop_page")
        elif action == "prices":
            prices_form = ShopPricesForm(request.POST, instance=settings_obj)
            if prices_form.is_valid():
                prices_form.instance.updated_by = request.user
                shown = prices_form.save().shop_show_prices
                messages.success(request, "Prices now show on the Shop page." if shown else "Prices are now hidden on the Shop page.")
                return redirect("store:shop_page")
        elif action == "video_sound":
            sound_form = QueueVideoSoundForm(request.POST, instance=settings_obj)
            if sound_form.is_valid():
                sound_form.instance.updated_by = request.user
                sound_form.save()
                messages.success(request, "Video sound setting saved.")
                return redirect("store:shop_page")
        elif action == "add_brand":
            brand_form = ShopBrandForm(request.POST, request.FILES)
            if brand_form.is_valid():
                shown = brand_form.save()
                messages.success(request, f"{shown.brand.name} now shows on the Shop page.")
                return redirect("store:shop_page")
        messages.error(request, "Please correct the errors below.")
    return render(request, "store/shop_page.html", {
        "size_form": size_form,
        "prices_form": ShopPricesForm(instance=settings_obj),
        "brand_form": brand_form,
        "banners": ShopBanner.objects.select_related("brand"),
        "brands": ShopBrand.objects.select_related("brand"),
        "payments": ShopPaymentOption.objects.all(),
        "videos": QueueVideo.objects.all(),
        "sound_form": QueueVideoSoundForm(instance=settings_obj),
    })


@admin_required
def banner_form_view(request, pk=None):
    banner = get_object_or_404(ShopBanner, pk=pk) if pk else None
    old_image = banner.image.name if banner else ""
    form = ShopBannerForm(request.POST or None, request.FILES or None, instance=banner)
    if request.method == "POST":
        if form.is_valid():
            saved = form.save()
            if old_image and saved.image.name != old_image:
                saved.image.storage.delete(old_image)
            messages.success(request, "Banner saved.")
            return redirect("store:shop_page")
        messages.error(request, "Please correct the errors below.")
    return render(request, "store/banner_form.html", {"form": form, "banner": banner})


@admin_required
def banner_delete_view(request, pk):
    banner = get_object_or_404(ShopBanner, pk=pk)
    if request.method == "POST":
        _delete_file(banner.image)
        banner.delete()
        messages.success(request, "Banner removed.")
    return redirect("store:shop_page")


@admin_required
def shop_brand_remove_view(request, pk):
    shown = get_object_or_404(ShopBrand.objects.select_related("brand"), pk=pk)
    if request.method == "POST":
        _delete_file(shown.logo)
        shown.delete()
        messages.success(request, f"{shown.brand.name} removed from the Shop page.")
    return redirect("store:shop_page")


@admin_required
def payment_option_form_view(request, pk=None):
    option = get_object_or_404(ShopPaymentOption, pk=pk) if pk else None
    old_logo = option.logo.name if option and option.logo else ""
    form = ShopPaymentOptionForm(request.POST or None, request.FILES or None, instance=option)
    if request.method == "POST":
        if form.is_valid():
            saved = form.save()
            if old_logo and saved.logo.name != old_logo:
                saved.logo.storage.delete(old_logo)
            messages.success(request, f"Payment option '{saved.name}' saved.")
            return redirect("store:shop_page")
        messages.error(request, "Please correct the errors below.")
    return render(request, "store/payment_option_form.html", {"form": form, "option": option})


@admin_required
def payment_option_delete_view(request, pk):
    option = get_object_or_404(ShopPaymentOption, pk=pk)
    if request.method == "POST":
        _delete_file(option.logo)
        option.delete()
        messages.success(request, f"Payment option '{option.name}' removed.")
    return redirect("store:shop_page")


@admin_required
def video_form_view(request, pk=None):
    video = get_object_or_404(QueueVideo, pk=pk) if pk else None
    old_file = video.video.name if video and video.video else ""
    form = QueueVideoForm(request.POST or None, request.FILES or None, instance=video)
    if request.method == "POST":
        if form.is_valid():
            saved = form.save()
            if old_file and saved.video.name != old_file:
                QueueVideo.video.field.storage.delete(old_file)
            messages.success(request, f"Video '{saved.title}' saved.")
            return redirect("store:shop_page")
        messages.error(request, "Please correct the errors below.")
    return render(request, "store/video_form.html", {"form": form, "video": video})


@admin_required
def video_delete_view(request, pk):
    video = get_object_or_404(QueueVideo, pk=pk)
    if request.method == "POST":
        _delete_file(video.video)
        video.delete()
        messages.success(request, f"Video '{video.title}' removed.")
    return redirect("store:shop_page")


# ---------- Shop QR code ----------


def _qr_target(request, settings_obj):
    """The address to draw: ?url= (an Administrator previewing another
    address), else the saved or detected Shop address."""
    url = (request.GET.get("url") or "").strip()
    if url and url.lower().startswith(("http://", "https://")) and len(url) <= 200:
        return url
    return shop_url(request, settings_obj)


@admin_required
def shop_qr_view(request):
    """Make a QR code that opens the Shop on customers' phones."""
    settings_obj = StoreSettings.load()
    if request.method == "POST":
        form = ShopQRForm(request.POST, instance=settings_obj)
        if form.is_valid():
            form.instance.updated_by = request.user
            form.save()
            messages.success(request, "Shop QR code settings saved.")
            return redirect("store:shop_qr")
        messages.error(request, "Please correct the errors below.")
    else:
        form = ShopQRForm(instance=settings_obj)
    return render(request, "store/shop_qr.html", {
        "form": form,
        "settings_obj": settings_obj,
        "target": shop_url(request, settings_obj),
        "detected": detected_urls(request),
    })


@admin_required
def shop_qr_image_view(request):
    settings_obj = StoreSettings.load()
    url = _qr_target(request, settings_obj)
    as_svg = request.GET.get("format") == "svg"
    if as_svg:
        response = HttpResponse(qr.to_svg(url), content_type="image/svg+xml")
    else:
        try:
            scale = max(2, min(int(request.GET.get("scale", 12)), 40))
        except ValueError:
            scale = 12
        response = HttpResponse(qr.to_png(url, scale=scale), content_type="image/png")
    if request.GET.get("download"):
        response["Content-Disposition"] = f'attachment; filename="shop-qr.{"svg" if as_svg else "png"}"'
    response["Cache-Control"] = "no-store"
    return response


@admin_required
def shop_qr_poster_view(request):
    """A printable 'Scan to shop' sign."""
    settings_obj = StoreSettings.load()
    url = _qr_target(request, settings_obj)
    return render(request, "store/shop_qr_poster.html", {
        "url": url,
        "svg": mark_safe(qr.to_svg(url)),
        "caption": settings_obj.qr_caption or "Scan to shop & order",
        "settings_obj": settings_obj,
    })


@admin_required
def version_view(request):
    """The system's version and release notes (Administrators only)."""
    from config.version import RELEASES

    return render(request, "store/version.html", {"releases": RELEASES})


# ---------- Backup ----------


@admin_required
def backup_view(request):
    """Make, download and delete database backups (Administrators only)."""
    from django.core.cache import cache

    from . import backup

    settings_obj = StoreSettings.load()
    form = BackupSettingsForm(instance=settings_obj)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "backup_now":
            try:
                path = backup.create_backup(user=request.user)
            except backup.BackupError as exc:
                messages.error(request, str(exc))
            else:
                messages.success(request, f"Backup made: {path.name}. Download it and keep a copy somewhere safe.")
            return redirect("store:backup")
        if action == "settings":
            form = BackupSettingsForm(request.POST, instance=settings_obj)
            if form.is_valid():
                form.instance.updated_by = request.user
                form.save()
                messages.success(request, "Backup settings saved.")
                return redirect("store:backup")
            messages.error(request, "Please correct the errors below.")
    backups = backup.list_backups()
    return render(request, "store/backup.html", {
        "form": form,
        "settings_obj": settings_obj,
        "backups": backups,
        "total_size": sum(b["size"] for b in backups),
        "folder": backup.backup_dir(),
        "copy_error": cache.get("backup:copy_error"),
    })


@admin_required
def backup_download_view(request, name):
    from django.http import FileResponse, Http404

    from .backup import backup_path

    path = backup_path(name)
    if path is None:
        raise Http404("Backup not found")
    return FileResponse(open(path, "rb"), as_attachment=True, filename=path.name)


@admin_required
def backup_delete_view(request, name):
    from django.http import Http404

    from .backup import backup_path

    if request.method != "POST":
        return redirect("store:backup")
    path = backup_path(name)
    if path is None:
        raise Http404("Backup not found")
    path.unlink(missing_ok=True)
    messages.success(request, f"Backup {name} deleted.")
    return redirect("store:backup")
