from django.conf import settings
from django.db import models


class Notification(models.Model):
    """One notification for one user (Administrators and Owners).

    Created only through notifications.services; users can mark them read
    but never edit or delete them from the app."""

    class Category(models.TextChoices):
        STOCK = "STOCK", "Stock Alert"
        COST = "COST", "Cost & Margin"
        RECEIVED = "RECEIVED", "Stock Received"
        USER = "USER", "User Change"
        PRODUCT = "PRODUCT", "Product Change"
        PRICE = "PRICE", "Price Change"
        SALE = "SALE", "Sales"
        CUSTOMER = "CUSTOMER", "Customers"
        ACCOUNTING = "ACCOUNTING", "Accounting"

    class Level(models.TextChoices):
        INFO = "info", "Info"
        SUCCESS = "success", "Success"
        WARNING = "warning", "Warning"
        DANGER = "danger", "Danger"

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    category = models.CharField(max_length=20, choices=Category.choices)
    level = models.CharField(max_length=10, choices=Level.choices, default=Level.INFO)
    title = models.CharField(max_length=150)
    message = models.TextField(blank=True)
    url = models.CharField(max_length=300, blank=True)
    # Identifies a condition alert (e.g. "expiring:42") so the same alert is
    # never sent to the same person twice.
    dedupe_key = models.CharField(max_length=100, blank=True)
    is_read = models.BooleanField(default=False)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["recipient", "is_read", "created_at"], name="notif_recipient_unread_idx"),
            models.Index(fields=["recipient", "dedupe_key"], name="notif_recipient_dedupe_idx"),
        ]

    def __str__(self):
        return f"{self.recipient} — {self.title}"

    @property
    def icon(self):
        return {
            self.Level.INFO: "bi-info-circle text-primary",
            self.Level.SUCCESS: "bi-check-circle text-success",
            self.Level.WARNING: "bi-exclamation-circle text-warning",
            self.Level.DANGER: "bi-x-circle text-danger",
        }.get(self.level, "bi-info-circle text-primary")
