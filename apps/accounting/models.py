"""Double-entry books for the store.

Only apps/accounting/services.py creates or changes journal entries. A
posted entry is never edited or deleted: it is corrected with a reversing
entry that links back to it (JournalEntry.reversal_of).
"""

from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Sum
from django.urls import reverse

ZERO = Decimal("0.00")


class AccountingError(Exception):
    """An accounting rule was broken; the message is shown to the user."""


class Account(models.Model):
    class Type(models.TextChoices):
        ASSET = "ASSET", "Asset"
        LIABILITY = "LIABILITY", "Liability"
        EQUITY = "EQUITY", "Equity"
        REVENUE = "REVENUE", "Revenue"
        EXPENSE = "EXPENSE", "Expense"

    class Balance(models.TextChoices):
        DEBIT = "DEBIT", "Debit"
        CREDIT = "CREDIT", "Credit"

    NATURAL_BALANCE = {
        Type.ASSET: Balance.DEBIT,
        Type.EXPENSE: Balance.DEBIT,
        Type.LIABILITY: Balance.CREDIT,
        Type.EQUITY: Balance.CREDIT,
        Type.REVENUE: Balance.CREDIT,
    }

    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=120)
    type = models.CharField(max_length=10, choices=Type.choices)
    # Usually follows the type; a contra account (e.g. Sales Discounts, a
    # revenue account with a debit balance) has the opposite.
    normal_balance = models.CharField(max_length=6, choices=Balance.choices)
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="children")
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    # System accounts are used by automatic postings: they cannot be deleted
    # and their type cannot change.
    is_system = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.name}"

    @property
    def is_debit_normal(self):
        return self.normal_balance == self.Balance.DEBIT

    @property
    def is_contra(self):
        return self.normal_balance != self.NATURAL_BALANCE[self.type]

    def signed(self, debit, credit):
        """Balance in this account's normal direction (positive = normal)."""
        return (debit - credit) if self.is_debit_normal else (credit - debit)

    def delete(self, *args, **kwargs):
        if self.is_system:
            raise AccountingError(f"{self} is a system account and cannot be deleted.")
        if self.lines.exists():
            raise AccountingError(f"{self} has journal lines. Deactivate it instead.")
        return super().delete(*args, **kwargs)


class AccountingSettings(models.Model):
    """Which account each automatic posting uses, plus VAT and alert settings.
    Only one row (pk=1): use AccountingSettings.load()."""

    # Account mapping. Field name = the key used by services.account_for().
    cash_on_hand = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Cash on hand")
    cash_in_bank = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Cash in bank")
    ewallet_clearing = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="E-wallet clearing (GCash / Maya)")
    card_clearing = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Card clearing")
    receivable_credit = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Accounts receivable – store credit")
    inventory = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Merchandise inventory")
    payable = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Accounts payable – suppliers")
    output_vat = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Output VAT payable")
    owner_capital = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Owner's capital")
    owner_drawings = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Owner's drawings")
    retained_earnings = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Retained earnings")
    sales_revenue = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Sales revenue")
    sales_discounts = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Sales discounts")
    cash_over = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Cash over (income)")
    cost_of_goods_sold = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Cost of goods sold")
    inventory_loss = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Inventory loss / damage")
    cash_short = models.ForeignKey(Account, models.PROTECT, related_name="+", verbose_name="Cash short (expense)")
    # Added later, so blank on old installs until the migration fills it.
    sales_returns = models.ForeignKey(
        Account, models.PROTECT, related_name="+", verbose_name="Sales returns", null=True, blank=True
    )

    vat_registered = models.BooleanField(
        "VAT registered", default=False,
        help_text="On: sale prices include VAT, and each sale is split into revenue and output VAT.",
    )
    vat_rate = models.DecimalField(
        "VAT rate (%)", max_digits=5, decimal_places=2, default=Decimal("12.00"),
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    cash_over_short_alert = models.DecimalField(
        "Cash over/short alert (₱)", max_digits=10, decimal_places=2, default=Decimal("100.00"),
        validators=[MinValueValidator(0)],
        help_text="Notify when a cash closing is over or short by more than this.",
    )
    bill_due_alert_days = models.PositiveIntegerField(
        "Bill due alert (days before)", default=3,
        help_text="Notify this many days before a supplier bill is due.",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    MAPPING_FIELDS = [
        "cash_on_hand", "cash_in_bank", "ewallet_clearing", "card_clearing", "receivable_credit", "inventory",
        "payable", "output_vat", "owner_capital", "owner_drawings", "retained_earnings", "sales_revenue",
        "sales_discounts", "cash_over", "cost_of_goods_sold", "inventory_loss", "cash_short", "sales_returns",
    ]

    class Meta:
        verbose_name = verbose_name_plural = "Accounting settings"

    def __str__(self):
        return "Accounting settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj = cls.objects.select_related(*cls.MAPPING_FIELDS).filter(pk=1).first()
        if obj is None:
            raise AccountingError(
                "The chart of accounts is not set up. Run: python manage.py seed_chart_of_accounts"
            )
        return obj


class AccountingPeriod(models.Model):
    """One calendar month. Nothing can be posted with a date inside a closed period."""

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        CLOSED = "CLOSED", "Closed"

    year = models.PositiveIntegerField()
    month = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(12)])
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.OPEN)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-year", "-month"]
        constraints = [models.UniqueConstraint(fields=["year", "month"], name="uniq_accounting_period")]

    def __str__(self):
        return self.start_date.strftime("%B %Y")

    @property
    def is_closed(self):
        return self.status == self.Status.CLOSED


class PeriodReopenLog(models.Model):
    period = models.ForeignKey(AccountingPeriod, on_delete=models.CASCADE, related_name="reopen_logs")
    reason = models.TextField()
    reopened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    reopened_by_name = models.CharField(max_length=150, blank=True)
    reopened_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-reopened_at"]


class JournalEntry(models.Model):
    class SourceType(models.TextChoices):
        SALE = "SALE", "Sale"
        SALE_RETURN = "SALE_RETURN", "Sale return / exchange"
        CREDIT_PAYMENT = "CREDIT_PAYMENT", "Credit payment"
        STOCK_RECEIPT = "STOCK_RECEIPT", "Stock receipt"
        STOCK_LOSS = "STOCK_LOSS", "Stock loss"
        EXPENSE = "EXPENSE", "Expense"
        SUPPLIER_BILL = "SUPPLIER_BILL", "Supplier bill"
        SUPPLIER_PAYMENT = "SUPPLIER_PAYMENT", "Supplier payment"
        CASH_CLOSING = "CASH_CLOSING", "Cash closing"
        OPENING = "OPENING", "Opening balances"
        MANUAL = "MANUAL", "Manual"
        REVERSAL = "REVERSAL", "Reversal"

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        POSTED = "POSTED", "Posted"
        REVERSED = "REVERSED", "Reversed"

    # Sources that come from other modules: corrected at the source, not by hand.
    AUTOMATIC_SOURCES = {
        SourceType.SALE, SourceType.CREDIT_PAYMENT, SourceType.STOCK_RECEIPT, SourceType.STOCK_LOSS,
        SourceType.EXPENSE, SourceType.SUPPLIER_BILL, SourceType.SUPPLIER_PAYMENT, SourceType.CASH_CLOSING,
    }

    entry_number = models.CharField(max_length=20, unique=True)
    date = models.DateField()
    description = models.CharField(max_length=255)
    source_type = models.CharField(max_length=20, choices=SourceType.choices, default=SourceType.MANUAL)
    # Primary key of the source row (Sale, CreditPayment, StockBatch, ...).
    # Null for manual entries, so the unique constraint does not apply to them.
    source_id = models.PositiveBigIntegerField(null=True, blank=True)
    # Lets one source have more than one kind of entry (e.g. a cash closing
    # "over_short"); together with source_type/source_id it is unique.
    purpose = models.CharField(max_length=30, default="main")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    reversal_of = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversed_by"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_by_name = models.CharField(max_length=150, blank=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    posted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-date", "-id"]
        verbose_name_plural = "Journal entries"
        constraints = [
            models.UniqueConstraint(fields=["source_type", "source_id", "purpose"], name="uniq_journal_source"),
        ]
        indexes = [models.Index(fields=["date", "status"]), models.Index(fields=["source_type", "source_id"])]

    def __str__(self):
        return self.entry_number

    @property
    def is_draft(self):
        return self.status == self.Status.DRAFT

    @property
    def is_automatic(self):
        return self.source_type in self.AUTOMATIC_SOURCES

    def totals(self):
        t = self.lines.aggregate(debit=Sum("debit"), credit=Sum("credit"))
        return t["debit"] or ZERO, t["credit"] or ZERO

    def save(self, *args, **kwargs):
        if self.pk:
            stored = JournalEntry.objects.filter(pk=self.pk).values_list("status", flat=True).first()
            if stored and stored != self.Status.DRAFT:
                allowed = {"status", "updated_at"}
                fields = set(kwargs.get("update_fields") or [])
                if not fields or not fields <= allowed or self.status != self.Status.REVERSED:
                    raise AccountingError(f"{self.entry_number} is posted and cannot be changed. Reverse it instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status != self.Status.DRAFT:
            raise AccountingError(f"{self.entry_number} is posted and cannot be deleted. Reverse it instead.")
        return super().delete(*args, **kwargs)

    def source_url(self):
        """Link to the record this entry came from, or ''."""
        if self.source_id is None:
            return ""
        S = self.SourceType
        try:
            if self.source_type == S.SALE:
                return reverse("sales:receipt", args=[self.source_id])
            if self.source_type == S.STOCK_RECEIPT:
                return reverse("inventory:stock_batch_detail", args=[self.source_id])
            if self.source_type == S.STOCK_LOSS:
                from apps.inventory.models import BatchConsumption

                batch_id = BatchConsumption.objects.filter(pk=self.source_id).values_list("batch_id", flat=True).first()
                return reverse("inventory:stock_batch_detail", args=[batch_id]) if batch_id else ""
            if self.source_type == S.CREDIT_PAYMENT:
                from apps.sales.models import CreditPayment

                cid = CreditPayment.objects.filter(pk=self.source_id).values_list("customer_id", flat=True).first()
                return reverse("sales:customer_edit", args=[cid]) if cid else ""
            if self.source_type == S.EXPENSE:
                return reverse("accounting:expense_detail", args=[self.source_id])
            if self.source_type == S.SUPPLIER_BILL:
                return reverse("accounting:bill_detail", args=[self.source_id])
            if self.source_type == S.SUPPLIER_PAYMENT:
                bill_id = SupplierPayment.objects.filter(pk=self.source_id).values_list("bill_id", flat=True).first()
                return reverse("accounting:bill_detail", args=[bill_id]) if bill_id else ""
            if self.source_type == S.CASH_CLOSING:
                return reverse("accounting:cash_closing_detail", args=[self.source_id])
            if self.source_type == S.REVERSAL:
                return reverse("accounting:journal_detail", args=[self.source_id])
        except Exception:  # a URL that no longer resolves must not break a report
            return ""
        return ""


class JournalLine(models.Model):
    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name="lines")
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="lines")
    debit = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    credit = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    memo = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(debit__gte=0) & models.Q(credit__gte=0), name="journalline_not_negative"),
            models.CheckConstraint(
                condition=(models.Q(debit__gt=0, credit=0) | models.Q(debit=0, credit__gt=0)),
                name="journalline_one_side",
            ),
        ]

    def __str__(self):
        side = f"Dr {self.debit}" if self.debit else f"Cr {self.credit}"
        return f"{self.account.code} {side}"

    def _entry_is_draft(self):
        status = JournalEntry.objects.filter(pk=self.entry_id).values_list("status", flat=True).first()
        return status in (None, JournalEntry.Status.DRAFT)

    def save(self, *args, **kwargs):
        if not self._entry_is_draft() and not getattr(self, "_posting", False):
            raise AccountingError("Lines of a posted entry cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if not self._entry_is_draft():
            raise AccountingError("Lines of a posted entry cannot be deleted.")
        return super().delete(*args, **kwargs)


class PaidFrom(models.TextChoices):
    """Where money for an expense or supplier payment came from."""

    CASH = "CASH", "Cash on hand"
    BANK = "BANK", "Cash in bank"
    EWALLET = "EWALLET", "E-wallet (GCash / Maya)"


class Expense(models.Model):
    class Status(models.TextChoices):
        POSTED = "POSTED", "Posted"
        VOIDED = "VOIDED", "Voided"

    date = models.DateField()
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="expenses", verbose_name="Expense account")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    paid_from = models.CharField(max_length=10, choices=PaidFrom.choices, default=PaidFrom.CASH)
    # Cash taken out of a cashier's drawer lowers that day's expected cash.
    drawer_cashier = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="drawer_expenses",
        verbose_name="Taken from the drawer of",
    )
    payee = models.CharField(max_length=150)
    reference = models.CharField("OR / invoice no.", max_length=64, blank=True)
    receipt_photo = models.ImageField(upload_to="expenses/%Y/%m/", blank=True)
    remarks = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.POSTED)
    void_reason = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_by_name = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "-id"]
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name="expense_amount_gt_0")]

    def __str__(self):
        return f"{self.payee} ₱{self.amount:,.2f}"


class SupplierBill(models.Model):
    class Status(models.TextChoices):
        UNPAID = "UNPAID", "Unpaid"
        PARTIAL = "PARTIAL", "Partial"
        PAID = "PAID", "Paid"

    supplier = models.ForeignKey("inventory.Supplier", on_delete=models.PROTECT, related_name="bills")
    bill_number = models.CharField("Supplier invoice / DR no.", max_length=100, blank=True)
    bill_date = models.DateField()
    due_date = models.DateField()
    # Bills made from received stock are posted by the stock receipt (Dr
    # Inventory, Cr Payable). A bill entered by hand posts its own entry to
    # debit_account.
    batches = models.ManyToManyField("inventory.StockBatch", blank=True, related_name="supplier_bills")
    debit_account = models.ForeignKey(
        Account, on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        help_text="For bills entered by hand: what was bought (inventory or an expense).",
    )
    amount = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    amount_paid = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.UNPAID)
    notes = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_date", "id"]

    def __str__(self):
        return f"{self.supplier} {self.bill_number or '#' + str(self.pk)}"

    @property
    def balance(self):
        return self.amount - self.amount_paid

    @property
    def from_stock(self):
        return self.debit_account_id is None

    def refresh_status(self):
        if self.amount_paid <= 0:
            self.status = self.Status.UNPAID
        elif self.amount_paid < self.amount:
            self.status = self.Status.PARTIAL
        else:
            self.status = self.Status.PAID


class SupplierPayment(models.Model):
    bill = models.ForeignKey(SupplierBill, on_delete=models.PROTECT, related_name="payments")
    date = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    paid_from = models.CharField(max_length=10, choices=PaidFrom.choices, default=PaidFrom.CASH)
    reference = models.CharField("Check / reference no.", max_length=64, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["date", "id"]
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name="supplierpayment_amount_gt_0")]


# Philippine peso bills and coins counted at closing: (key, label, value).
DENOMINATIONS = [
    ("b1000", "₱1,000 bill", Decimal("1000")),
    ("b500", "₱500 bill", Decimal("500")),
    ("b200", "₱200 bill", Decimal("200")),
    ("b100", "₱100 bill", Decimal("100")),
    ("b50", "₱50 bill", Decimal("50")),
    ("b20", "₱20 bill", Decimal("20")),
    ("c20", "₱20 coin", Decimal("20")),
    ("c10", "₱10 coin", Decimal("10")),
    ("c5", "₱5 coin", Decimal("5")),
    ("c1", "₱1 coin", Decimal("1")),
    ("c025", "25¢ coin", Decimal("0.25")),
    ("c005", "5¢ coin", Decimal("0.05")),
    ("c001", "1¢ coin", Decimal("0.01")),
]


class CashClosing(models.Model):
    """One cashier's drawer count for one day. Locked once saved."""

    cashier = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="cash_closings"
    )
    cashier_name = models.CharField(max_length=150, blank=True)
    date = models.DateField()
    cash_sales = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    cash_credit_payments = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    cash_expenses = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    # Returns / exchanges: cash paid back to customers less cash collected on
    # dearer exchanges (positive = cash went out of the drawer).
    cash_returns = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    expected_cash = models.DecimalField(max_digits=14, decimal_places=2)
    counted_cash = models.DecimalField(max_digits=14, decimal_places=2)
    difference = models.DecimalField(max_digits=14, decimal_places=2)  # counted - expected
    denominations = models.JSONField(default=dict)  # {key: count}
    ewallet_total = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    ewallet_count = models.PositiveIntegerField(default=0)
    card_total = models.DecimalField(max_digits=14, decimal_places=2, default=ZERO)
    card_count = models.PositiveIntegerField(default=0)
    notes = models.CharField(max_length=255, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    closed_by_name = models.CharField(max_length=150, blank=True)
    closed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-date", "cashier_name"]
        constraints = [models.UniqueConstraint(fields=["cashier", "date"], name="uniq_cash_closing_per_day")]

    def __str__(self):
        return f"{self.cashier_name} {self.date}"

    @property
    def status_label(self):
        if self.difference > 0:
            return "Over"
        if self.difference < 0:
            return "Short"
        return "Balanced"

    def save(self, *args, **kwargs):
        if self.pk and CashClosing.objects.filter(pk=self.pk).exists():
            raise ValidationError("A closed day is locked and cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("A closed day is locked and cannot be deleted.")
