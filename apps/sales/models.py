from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


class Customer(models.Model):
    """A registered customer. VIP customers get their discount_percent off
    automatically when the cashier picks them at the POS.

    Store credit: with an ID on file and a credit_limit above zero, the
    customer can buy on credit ("charge") up to the limit. credit_balance is
    what they owe; only sales.services changes it (credit sales add, credit
    payments subtract), with the customer row locked."""

    class IdType(models.TextChoices):
        PHILSYS = "PHILSYS", "PhilSys National ID"
        DRIVERS = "DRIVERS", "Driver's License"
        UMID = "UMID", "UMID / SSS / GSIS"
        PASSPORT = "PASSPORT", "Passport"
        PRC = "PRC", "PRC ID"
        POSTAL = "POSTAL", "Postal ID"
        VOTERS = "VOTERS", "Voter's ID"
        TIN = "TIN", "TIN ID"
        COMPANY = "COMPANY", "Company / School ID"
        OTHER = "OTHER", "Other government ID"

    name = models.CharField(max_length=150)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    is_vip = models.BooleanField("VIP", default=False)
    discount_percent = models.DecimalField(
        "VIP discount (%)",
        max_digits=5,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Taken off every purchase while the customer is VIP.",
    )
    # Identification card (needed before credit can be given).
    id_type = models.CharField("ID type", max_length=20, choices=IdType.choices, blank=True)
    id_number = models.CharField("ID number", max_length=50, blank=True)
    id_photo = models.ImageField("ID photo", upload_to="customers/ids/%Y/", blank=True)
    # Store credit.
    credit_limit = models.DecimalField(
        "Credit limit (₱)",
        max_digits=12,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0)],
        help_text="Most the customer may owe at one time. 0 = no credit.",
    )
    credit_balance = models.DecimalField("Balance owed (₱)", max_digits=12, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["phone"]), models.Index(fields=["name"])]

    def __str__(self):
        return self.name

    @property
    def vip_discount(self):
        """The discount % that applies at the POS (0 unless VIP)."""
        return self.discount_percent if self.is_vip else 0

    @property
    def has_id_on_file(self):
        return bool(self.id_type and self.id_number)

    @property
    def can_buy_on_credit(self):
        return self.is_active and self.has_id_on_file and self.credit_limit > 0

    @property
    def credit_available(self):
        return max(self.credit_limit - self.credit_balance, 0)


class Sale(models.Model):
    """One completed checkout at the POS. Created only by services.create_sale(),
    which also takes the stock out of the batches (FIFO) in the same transaction."""

    class PaymentMethod(models.TextChoices):
        CASH = "CASH", "Cash"
        E_WALLET = "E_WALLET", "E-wallet (GCash / Maya)"
        CARD = "CARD", "Card"
        CREDIT = "CREDIT", "Store credit"

    # Set right after the row is created: OR-YYYYMMDD-<id>, so it is always unique.
    receipt_number = models.CharField(max_length=32, unique=True, null=True, blank=True)
    cashier = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="sales"
    )
    cashier_name = models.CharField(max_length=150, blank=True)  # kept if the user is deleted
    class DiscountType(models.TextChoices):
        NONE = "NONE", "No discount"
        VIP = "VIP", "VIP discount"
        MANUAL = "MANUAL", "Manual discount"

    payment_method = models.CharField(max_length=10, choices=PaymentMethod.choices, default=PaymentMethod.CASH)
    # GCash/Maya reference no. or card approval/transaction no., for checking the
    # payment against the e-wallet or card terminal record. NULL for cash, so the
    # unique constraint below only applies to real reference numbers.
    payment_reference = models.CharField("Transaction / reference no.", max_length=64, null=True, blank=True)
    customer = models.ForeignKey(
        Customer, on_delete=models.SET_NULL, null=True, blank=True, related_name="sales"
    )
    customer_name = models.CharField(max_length=150, blank=True)  # snapshot
    item_count = models.PositiveIntegerField(default=0)
    # subtotal = sum of the lines; total = subtotal - discount_amount (what was paid).
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_type = models.CharField(max_length=10, choices=DiscountType.choices, default=DiscountType.NONE)
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_reason = models.CharField(max_length=200, blank=True)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    amount_tendered = models.DecimalField(max_digits=12, decimal_places=2)
    change_due = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # FIFO cost of the units sold (sum of the batch costs they came from).
    cost_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    # Store credit sales: what the customer owed right after this sale.
    credit_balance_after = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Void: the whole sale was cancelled (same day only; see returns.py). A
    # voided sale stays on record but no longer counts in sales totals.
    voided_at = models.DateTimeField(null=True, blank=True)
    voided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    void_reason = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["created_at"]),
            models.Index(fields=["cashier", "created_at"]),
        ]
        constraints = [
            # One GCash / card transaction can confirm only one sale.
            models.UniqueConstraint(
                fields=["payment_method", "payment_reference"], name="uniq_sale_payment_reference"
            ),
        ]

    def __str__(self):
        return self.receipt_number or f"Sale #{self.pk}"

    @property
    def gross_profit(self):
        return self.total - self.cost_total

    @property
    def is_voided(self):
        return self.voided_at is not None

    @property
    def discount_label(self):
        if self.discount_type == self.DiscountType.NONE:
            return ""
        prefix = "VIP discount" if self.discount_type == self.DiscountType.VIP else "Discount"
        if self.discount_percent is not None:
            return f"{prefix} ({self.discount_percent.normalize():f}%)"
        return prefix


class SaleItem(models.Model):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("inventory.Product", on_delete=models.PROTECT, related_name="sale_items")
    # Snapshots, so old receipts read the same after a product is renamed.
    product_name = models.CharField(max_length=200)
    sku = models.CharField(max_length=64)
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    line_total = models.DecimalField(max_digits=14, decimal_places=2)
    cost_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    # Brought back by the customer (return / exchange / void) and the money
    # credited for them, so a line is never returned or refunded twice.
    quantity_returned = models.PositiveIntegerField(default=0)
    amount_returned = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="saleitem_qty_gt_0"),
            models.CheckConstraint(
                condition=models.Q(quantity_returned__lte=models.F("quantity")), name="saleitem_returned_lte_qty"
            ),
        ]

    def __str__(self):
        return f"{self.quantity} × {self.product_name}"

    @property
    def quantity_returnable(self):
        return self.quantity - self.quantity_returned


class SaleReturn(models.Model):
    """A void, return or exchange against one sale. Created only by
    sales.returns, which also moves the stock and posts the books in the
    same transaction."""

    class Kind(models.TextChoices):
        VOID = "VOID", "Void"
        RETURN = "RETURN", "Return"
        EXCHANGE = "EXCHANGE", "Exchange"

    number = models.CharField(max_length=32, unique=True, null=True, blank=True)  # RT-YYYYMMDD-<id>
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name="returns")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    reason = models.CharField(max_length=200)
    processed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    processed_by_name = models.CharField(max_length=150, blank=True)
    # Value of the items brought back (their share of what was paid) and of the
    # items given in exchange (today's prices).
    returned_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    replacement_total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # Money back to the customer, and how (Sale.PaymentMethod value).
    refund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    refund_method = models.CharField(max_length=10, choices=Sale.PaymentMethod.choices, blank=True)
    # Money the customer paid for a dearer exchange, and how.
    collected_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    collected_method = models.CharField(max_length=10, choices=Sale.PaymentMethod.choices, blank=True)
    payment_reference = models.CharField(max_length=64, blank=True)
    amount_tendered = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    change_due = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    # FIFO cost: returned units put back on the shelf / damaged / given out.
    cost_restocked = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cost_damaged = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    cost_replacement = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["created_at"]), models.Index(fields=["processed_by", "created_at"])]

    def __str__(self):
        return self.number or f"Return #{self.pk}"

    @property
    def net_amount(self):
        """+ the customer paid more, − the customer got money back."""
        return self.collected_amount - self.refund_amount


class SaleReturnItem(models.Model):
    sale_return = models.ForeignKey(SaleReturn, on_delete=models.CASCADE, related_name="items")
    # Returned lines point at the sale line; replacement lines have none.
    sale_item = models.ForeignKey(SaleItem, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    product = models.ForeignKey("inventory.Product", on_delete=models.PROTECT, related_name="+")
    product_name = models.CharField(max_length=200)
    sku = models.CharField(max_length=64)
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    line_total = models.DecimalField(max_digits=14, decimal_places=2)
    cost_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    is_replacement = models.BooleanField(default=False)
    restocked = models.BooleanField(default=True)  # returned lines: back on the shelf, or damaged

    class Meta:
        ordering = ["is_replacement", "id"]
        constraints = [models.CheckConstraint(condition=models.Q(quantity__gt=0), name="salereturnitem_qty_gt_0")]

    def __str__(self):
        return f"{'+' if self.is_replacement else '−'}{self.quantity} × {self.product_name}"


class CreditPayment(models.Model):
    """Money a customer paid toward their store-credit balance. Created only
    by services.record_credit_payment()."""

    class Method(models.TextChoices):
        CASH = "CASH", "Cash"
        E_WALLET = "E_WALLET", "E-wallet (GCash / Maya)"
        CARD = "CARD", "Card"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="credit_payments")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.CASH)
    reference = models.CharField("Reference no.", max_length=64, blank=True)
    notes = models.CharField(max_length=200, blank=True)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    received_by_name = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="creditpayment_amount_gt_0"),
        ]

    def __str__(self):
        return f"{self.customer} paid ₱{self.amount:,.2f}"


class CustomerLog(models.Model):
    """One change to a customer's record: registration, edited details,
    credit limit, VIP, ID or active status. Purchases and credit payments
    are not copied here; the customer log pages read them from Sale and
    CreditPayment (see sales.customer_log)."""

    class Action(models.TextChoices):
        REGISTERED = "REGISTERED", "Registered"
        CREDIT_LIMIT = "CREDIT_LIMIT", "Credit limit changed"
        CREDIT_REQUEST = "CREDIT_REQUEST", "Credit limit request"
        VIP = "VIP", "VIP changed"
        ID = "ID", "ID updated"
        STATUS = "STATUS", "Status changed"
        UPDATED = "UPDATED", "Details updated"

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="logs")
    action = models.CharField(max_length=20, choices=Action.choices)
    description = models.CharField(max_length=255)
    changes = models.JSONField(default=list, blank=True)  # [{"field", "old", "new"}, ...]
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    user_name = models.CharField(max_length=150, blank=True)  # kept if the user is deleted
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return f"{self.customer} · {self.get_action_display()}"


class CreditLimitRequest(models.Model):
    """A cashier asks for a credit limit for a customer; the Owner or
    Accounting (Set credit limits permission) approves, with the amount
    asked or another one, or rejects it. One pending request per customer."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        CANCELLED = "CANCELLED", "Cancelled"

    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name="credit_requests")
    current_limit = models.DecimalField(max_digits=12, decimal_places=2)
    requested_limit = models.DecimalField(max_digits=12, decimal_places=2)
    reason = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    requested_by_name = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    approved_limit = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    decision_note = models.CharField(max_length=255, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    decided_by_name = models.CharField(max_length=150, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        # "One pending request per customer" is checked in sales.credit_requests
        # with the customer row locked (MySQL has no partial unique indexes).

    def __str__(self):
        return f"{self.customer} · ₱{self.requested_limit:,.2f} ({self.get_status_display()})"


class CounterOrder(models.Model):
    """An order a customer builds on the public Shop page and pays for at
    the counter. The cashier verifies it, loads it into the POS and takes
    payment; the finished sale is linked here. Prices are re-read from the
    database at the POS, so `total` is only the estimate the customer saw."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Waiting at counter"
        PAID = "PAID", "Paid"
        CANCELLED = "CANCELLED", "Cancelled"
        EXPIRED = "EXPIRED", "Expired"

    order_date = models.DateField(default=timezone.localdate, db_index=True)
    number = models.PositiveIntegerField()  # 1, 2, 3 ... each day
    token = models.CharField(max_length=32, unique=True)  # the customer's status-page link
    customer_name = models.CharField(max_length=100, blank=True)
    customer_phone = models.CharField(max_length=30, blank=True)
    note = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    item_count = models.PositiveIntegerField(default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    sale = models.OneToOneField(Sale, on_delete=models.SET_NULL, null=True, blank=True, related_name="counter_order")
    handled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    handled_by_name = models.CharField(max_length=150, blank=True)
    handled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=255, blank=True)
    # Set when a cashier opens the order in the POS, so the customer's page can
    # show "the cashier is checking your order".
    serving_by_name = models.CharField(max_length=150, blank=True)
    serving_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [models.UniqueConstraint(fields=["order_date", "number"], name="uniq_counter_order_number")]

    def __str__(self):
        return f"Order {self.code}"

    @property
    def code(self):
        return f"{self.number:03d}"

    @property
    def scan_code(self):
        """Printed as a barcode on the customer's order slip; scanning it at
        the POS loads the order (see sales.counter_orders.SCAN_CODE)."""
        return f"ORD-{self.pk}"


class CounterOrderItem(models.Model):
    order = models.ForeignKey(CounterOrder, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("inventory.Product", on_delete=models.PROTECT, related_name="+")
    product_name = models.CharField(max_length=200)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    quantity = models.PositiveIntegerField()
    line_total = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        ordering = ["pk"]
