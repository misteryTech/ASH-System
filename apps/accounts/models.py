from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.contrib.sessions.models import Session
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    class Roles(models.TextChoices):
        ADMIN = "ADMIN", "Administrator"
        OWNER = "OWNER", "Owner"
        CEO = "CEO", "CEO"
        INVENTORY = "INVENTORY", "Inventory In-Charge"
        CASHIER = "CASHIER", "Cashier"
        ACCOUNTING = "ACCOUNTING", "Accounting In-Charge"

    email = models.EmailField(unique=True)
    role = models.CharField(max_length=20, choices=Roles.choices, default=Roles.CASHIER)
    profile_image = models.ImageField(upload_to="profile_images/", blank=True, null=True)
    # Session that currently owns this account; used to prevent simultaneous logins.
    active_session_key = models.CharField(max_length=40, blank=True, default="", editable=False)
    last_activity = models.DateTimeField(null=True, blank=True, editable=False)
    # Set when an Administrator gives the user a temporary password; the user
    # is sent to Change Password until they pick a new one.
    must_change_password = models.BooleanField(default=False, editable=False)

    REQUIRED_FIELDS = ["email", "role"]

    class Meta:
        ordering = ["-date_joined"]

    def __str__(self):
        return self.get_full_name() or self.username

    def has_other_active_session(self, current_session_key=None):
        """True if this account is in use by a different, still-live session.

        A session counts as live while it exists, has not expired, and had activity
        within SINGLE_LOGIN_IDLE_MINUTES. This lets an account be reused after a
        browser was closed without logging out.
        """
        key = self.active_session_key
        if not key or key == current_session_key or not self.last_activity:
            return False
        idle_limit = timedelta(minutes=settings.SINGLE_LOGIN_IDLE_MINUTES)
        if timezone.now() - self.last_activity > idle_limit:
            return False
        return Session.objects.filter(session_key=key, expire_date__gt=timezone.now()).exists()

    @property
    def is_administrator(self):
        return self.role == self.Roles.ADMIN

    @property
    def is_owner(self):
        return self.role == self.Roles.OWNER

    @property
    def is_ceo(self):
        return self.role == self.Roles.CEO

    @property
    def is_business_viewer(self):
        """Owner or CEO: read-only access to the business reports."""
        return self.role in (self.Roles.OWNER, self.Roles.CEO)

    @property
    def is_inventory_incharge(self):
        return self.role == self.Roles.INVENTORY

    @property
    def is_cashier(self):
        return self.role == self.Roles.CASHIER

    @property
    def is_accounting_incharge(self):
        return self.role == self.Roles.ACCOUNTING


class RolePermission(models.Model):
    """One row = the role may use that part of the system. Edited by
    Administrators on the Roles & Permissions page. The Administrator role
    is not stored here: it always has every permission."""

    class Permission(models.TextChoices):
        PRODUCTS_VIEW = "products_view", "View products"
        INVENTORY_MANAGE = "inventory_manage", "Manage inventory"
        INCOMING_STOCK_VIEW = "incoming_stock_view", "Incoming stock"
        COST_MONITOR_VIEW = "cost_monitor_view", "Cost Monitor"
        LABELS_REPRINT = "labels_reprint", "Reprint batch labels"
        ACTIVITY_LOG_VIEW = "activity_log_view", "Activity logs"
        POS_SELL = "pos_sell", "Sell (POS)"
        SALES_VIEW = "sales_view", "Sales history"
        POS_DISCOUNT = "pos_discount", "Give discounts"
        POS_RETURNS = "pos_returns", "Void, return & exchange"
        CUSTOMERS_MANAGE = "customers_manage", "Register customers"
        CUSTOMERS_VIP = "customers_vip", "Set VIP discounts"
        CUSTOMERS_CREDIT = "customers_credit", "Set credit limits"
        CREDIT_REQUEST = "credit_request", "Request credit limits"
        CREDIT_PAYMENTS = "credit_payments", "Receive credit payments"
        FIN_REPORTS_VIEW = "fin_reports_view", "View financial reports"
        EXPENSES_RECORD = "expenses_record", "Record expenses"
        PAYABLES_MANAGE = "payables_manage", "Manage payables"
        CASH_CLOSING_OWN = "cash_closing_own", "Cash closing (own drawer)"
        CASH_CLOSING_ALL = "cash_closing_all", "Cash closing (all cashiers)"
        JOURNAL_MANUAL = "journal_manual", "Manual journal entries"
        ACCOUNTING_SETUP = "accounting_setup", "Chart of accounts & periods"

    role = models.CharField(max_length=20, choices=User.Roles.choices)
    permission = models.CharField(max_length=40, choices=Permission.choices)

    class Meta:
        ordering = ["role", "permission"]
        constraints = [
            models.UniqueConstraint(fields=["role", "permission"], name="uniq_role_permission"),
        ]

    def __str__(self):
        return f"{self.get_role_display()}: {self.get_permission_display()}"


class PasswordResetRequest(models.Model):
    """A user's request (from the login page) for an Administrator to reset
    their password. Approving it gives the user a one-time temporary password
    that must be changed at the next login."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="password_reset_requests")
    identifier = models.CharField("Username or email entered", max_length=254)
    message = models.TextField("Message from the user", blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    requested_at = models.DateTimeField(auto_now_add=True)
    handled_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    handled_at = models.DateTimeField(null=True, blank=True)
    admin_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-requested_at", "-id"]
        indexes = [models.Index(fields=["status", "requested_at"], name="pwreset_status_idx")]

    def __str__(self):
        return f"Password reset for {self.user.username} ({self.get_status_display()})"

    @property
    def status_badge_class(self):
        return {
            self.Status.PENDING: "bg-warning text-dark",
            self.Status.APPROVED: "bg-success",
            self.Status.REJECTED: "bg-secondary",
        }[self.status]
