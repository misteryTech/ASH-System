from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

DEFAULT_MERCHANT_NAME = "ASH System"
CACHE_KEY = "store:branding"


class StoreSettings(models.Model):
    """The store's branding, shown on every page. There is only ever one row
    (pk=1): use StoreSettings.load() to read it."""

    merchant_name = models.CharField(max_length=100, default=DEFAULT_MERCHANT_NAME)
    # Shown as the logo in the header and login page, and as the browser-tab
    # icon. Blank means the built-in logo is used.
    icon = models.ImageField(upload_to="store/", blank=True)
    # Highest discount a cashier may give with the POS Discount button
    # (VIP discounts and Administrators are not limited by it).
    max_manual_discount_percent = models.DecimalField(
        "Max manual discount (%)",
        max_digits=5,
        decimal_places=2,
        default=Decimal("20.00"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Highest discount a cashier can give with the POS Discount button. Administrators are not limited.",
    )
    # POS keyboard shortcuts {action: key}; see apps/store/shortcuts.py.
    # Empty means every action uses its default key.
    pos_shortcuts = models.JSONField("POS keyboard shortcuts", default=dict, blank=True)
    # Public Shop page (front page).
    queue_video_sound = models.BooleanField(
        "Play video sound", default=False,
        help_text="Off: the waiting-area videos play muted. Sound is always paused while a number is called.",
    )
    shop_page_size = models.PositiveSmallIntegerField(
        "Items per page", default=24, validators=[MinValueValidator(8), MaxValueValidator(96)],
        help_text="How many items the Shop page shows before the page numbers.",
    )
    shop_show_prices = models.BooleanField(
        "Show prices to customers", default=True,
        help_text="Off: the Shop page, the customer's order and the order slip show no prices. The cashier still sees them, and customers see the total once they have paid.",
    )
    # Address the Shop QR code opens. Blank: the server's own network address
    # is detected (see apps/store/shop_link.py).
    shop_public_url = models.URLField(
        "Shop address for the QR code", max_length=200, blank=True,
        help_text="Leave blank to use this computer's network address. Set it if customers reach the Shop by another address (for example a domain name).",
    )
    qr_caption = models.CharField(
        "QR poster text", max_length=80, blank=True, default="Scan to shop & order",
    )
    # Backups (Administration > Backup; see apps/store/backup.py).
    backup_auto = models.BooleanField(
        "Back up automatically every day", default=False,
        help_text="A backup is made once a day, the first time the system is used after 24 hours.",
    )
    backup_keep = models.PositiveSmallIntegerField(
        "Backups to keep", default=14, validators=[MinValueValidator(1), MaxValueValidator(365)],
        help_text="Older backups are deleted from the backup folder when a new one is made.",
    )
    backup_copy_dir = models.CharField(
        "Also copy each backup to", max_length=255, blank=True,
        help_text="Optional folder on another drive, a USB drive or a shared folder, e.g. D:\\Rubix Backups.",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        verbose_name = "Store settings"
        verbose_name_plural = "Store settings"

    def __str__(self):
        return self.merchant_name

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
        cache.delete(CACHE_KEY)

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


def get_branding():
    """{"name": ..., "icon_url": ... or ""} for templates, cached until the
    settings are saved again."""
    branding = cache.get(CACHE_KEY)
    if branding is None:
        obj = StoreSettings.load()
        branding = {
            "name": obj.merchant_name or DEFAULT_MERCHANT_NAME,
            "icon_url": obj.icon.url if obj.icon else "",
        }
        cache.set(CACHE_KEY, branding, timeout=None)
    return branding


class ShopBanner(models.Model):
    """A slide in the banner slideshow at the top of the public Shop page."""

    image = models.ImageField(upload_to="shop/banners/", help_text="Wide picture, about 1600 × 500 pixels.")
    title = models.CharField(max_length=100, blank=True)
    subtitle = models.CharField(max_length=200, blank=True)
    button_text = models.CharField(max_length=40, blank=True, help_text="e.g. Shop now. Leave blank for no button.")
    brand = models.ForeignKey(
        "inventory.Brand", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="The button shows this brand's items.",
    )
    link = models.URLField(blank=True, help_text="Or a web address to open instead of a brand.")
    is_active = models.BooleanField("Show on the Shop page", default=True)
    sort_order = models.PositiveSmallIntegerField("Order", default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "pk"]

    def __str__(self):
        return self.title or f"Banner {self.pk}"


class ShopBrand(models.Model):
    """A brand shown in the "Shop by brand" row of the public Shop page."""

    brand = models.OneToOneField("inventory.Brand", on_delete=models.CASCADE, related_name="shop_feature")
    logo = models.ImageField(upload_to="shop/brands/", blank=True, help_text="Optional; the name is shown without it.")
    sort_order = models.PositiveSmallIntegerField("Order", default=0)

    class Meta:
        ordering = ["sort_order", "brand__name"]

    def __str__(self):
        return self.brand.name


class ShopPaymentOption(models.Model):
    """A way to pay at the counter, listed at the bottom of the Shop page."""

    name = models.CharField(max_length=60, help_text="e.g. Cash, GCash, Maya, Visa / Mastercard")
    logo = models.ImageField(upload_to="shop/payments/", blank=True, help_text="Optional; an icon is shown without it.")
    details = models.CharField(max_length=120, blank=True, help_text="Optional, e.g. GCash: 0917 123 4567 (ASH Store)")
    is_active = models.BooleanField("Show on the Shop page", default=True)
    sort_order = models.PositiveSmallIntegerField("Order", default=0)

    class Meta:
        ordering = ["sort_order", "pk"]

    def __str__(self):
        return self.name

    @property
    def icon(self):
        """Bootstrap icon used when there is no logo."""
        name = self.name.lower()
        if "cash" in name:
            return "bi-cash-stack"
        if any(w in name for w in ("card", "visa", "master", "credit", "debit")):
            return "bi-credit-card"
        if any(w in name for w in ("gcash", "maya", "wallet", "qr")):
            return "bi-phone"
        if "bank" in name or "transfer" in name:
            return "bi-bank"
        return "bi-wallet2"


class QueueVideo(models.Model):
    """A video played on the queue display board in the waiting area: an
    uploaded file (plays offline) or a YouTube link (needs internet)."""

    title = models.CharField(max_length=100)
    video = models.FileField("Video file", upload_to="shop/videos/", blank=True,
                             help_text="MP4 or WebM, up to 300 MB. Plays without internet.")
    youtube_url = models.URLField("YouTube link", blank=True, help_text="Or paste a YouTube link (needs internet).")
    is_active = models.BooleanField("Play on the queue display", default=True)
    sort_order = models.PositiveSmallIntegerField("Order", default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "pk"]

    def __str__(self):
        return self.title

    @property
    def youtube_id(self):
        from .video import youtube_id

        return youtube_id(self.youtube_url)
