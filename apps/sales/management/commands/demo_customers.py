"""Load or remove sample customers for trying out the Customer Credit report
and the customer logs.

    python manage.py demo_customers           # add the sample customers
    python manage.py demo_customers --remove  # delete them again

Sample customers have notes starting with [DEMO]; their sales have receipt
numbers starting with DEMO- and sell one inactive sample product. They do
not touch real stock, and they are never posted to the general ledger
(backfill_journal_entries skips them), so removing them leaves the books
as they were. The sample sales do show in sales history and sales totals
until they are removed."""

import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounting.models import JournalEntry
from apps.inventory.models import Category, Product
from apps.sales import customer_log
from apps.sales.customer_log import DEMO_NOTE, DEMO_RECEIPT_PREFIX
from apps.sales.models import CreditPayment, Customer, Sale, SaleItem

D = Decimal
DEMO_SKU = "DEMO-SAMPLE-ITEM"
DEMO_CATEGORY = "Demo (sample data)"
NOTE = f"{DEMO_NOTE} Sample customer. Remove with: python manage.py demo_customers --remove"

# Each customer: registration fields, then events oldest first.
#   ("credit", days_ago, amount, items)          bought on credit
#   ("buy", days_ago, amount, method, items)     bought and paid at once
#   ("pay", days_ago, amount, method, reference) paid toward the balance
#   ("edit", days_ago, {field: value})           changed the customer record
ID = {"id_type": "PHILSYS", "id_number": None}
SAMPLES = [
    ("Maria Santos", 75, {"phone": "0917 555 0101", "credit_limit": "5000", **ID}, [
        ("credit", 60, "1850.00", 3), ("pay", 45, "1000.00", "CASH", ""),
        ("credit", 20, "1200.00", 2), ("pay", 6, "500.00", "E_WALLET", "GC-7781203"),
    ]),
    ("Jose Reyes", 70, {"phone": "0918 555 0102", "credit_limit": "3000", **ID}, [
        ("credit", 40, "1450.00", 2), ("credit", 18, "1200.00", 1),
    ]),
    ("Ana Dizon", 65, {"phone": "0919 555 0103", "credit_limit": "4000", **ID}, [
        ("credit", 50, "2200.00", 4), ("edit", 30, {"credit_limit": "1500"}),
        ("pay", 9, "300.00", "CASH", ""),
    ]),
    ("Ramon Cruz", 80, {"phone": "0920 555 0104", "credit_limit": "2000", **ID}, [
        ("credit", 55, "950.00", 2), ("pay", 35, "950.00", "CASH", ""),
        ("buy", 12, "480.00", "CASH", 1),
    ]),
    ("Liza Mendoza", 90, {"phone": "0921 555 0105", "is_vip": True, "discount_percent": "10"}, [
        ("buy", 40, "2350.00", "CASH", 5), ("buy", 15, "860.00", "E_WALLET", 2),
        ("edit", 14, {"discount_percent": "15"}), ("buy", 3, "1275.00", "CARD", 3),
    ]),
    ("Pedro Bautista", 85, {"phone": "0922 555 0106", "credit_limit": "1500", **ID}, [
        ("credit", 70, "900.00", 2), ("pay", 50, "300.00", "CASH", ""),
        ("edit", 25, {"is_active": False}),
    ]),
    ("Carlo Villanueva", 20, {"phone": "0923 555 0107", "credit_limit": "1000"}, [
        ("buy", 19, "650.00", "CASH", 1),
    ]),
    ("Grace Ramos", 100, {"phone": "0924 555 0108", "credit_limit": "2000", **ID}, [
        ("credit", 48, "1200.00", 2), ("edit", 28, {"credit_limit": "3500", "phone": "0995 555 0188"}),
        ("credit", 4, "750.00", 1), ("pay", 2, "750.00", "CARD", "BDO-552190"),
    ]),
]


class Command(BaseCommand):
    help = "Add sample customers with credit purchases, payments and logs (or remove them with --remove)."

    def add_arguments(self, parser):
        parser.add_argument("--remove", action="store_true", help="Delete the sample customers and their sales.")

    def handle(self, *args, remove=False, **options):
        if remove:
            self.remove()
        else:
            self.load()

    # ------------------------------------------------------------ remove

    def remove(self):
        customers = Customer.objects.filter(notes__startswith=DEMO_NOTE)
        sales = Sale.objects.filter(receipt_number__startswith=DEMO_RECEIPT_PREFIX)
        payments = CreditPayment.objects.filter(customer__in=customers)
        posted = JournalEntry.objects.filter(
            source_type=JournalEntry.SourceType.SALE, source_id__in=list(sales.values_list("pk", flat=True))
        ).exists() or JournalEntry.objects.filter(
            source_type=JournalEntry.SourceType.CREDIT_PAYMENT, source_id__in=list(payments.values_list("pk", flat=True))
        ).exists()
        if posted:
            raise CommandError("Some sample sales or payments were posted to the journal; remove those entries first.")
        with transaction.atomic():
            counts = (sales.count(), payments.count(), customers.count())
            sales.delete()
            payments.delete()
            customers.delete()  # their logs go with them
            Product.all_objects.filter(sku=DEMO_SKU).delete()
            Category.objects.filter(name=DEMO_CATEGORY, products__isnull=True).delete()
        self.stdout.write(self.style.SUCCESS(
            f"Removed {counts[2]} sample customers, {counts[0]} sample sales and {counts[1]} payments."
        ))

    # ------------------------------------------------------------ load

    def load(self):
        if Customer.objects.filter(notes__startswith=DEMO_NOTE).exists():
            raise CommandError("The sample customers are already loaded. Run with --remove first to load them again.")
        self.user = (
            get_user_model().objects.filter(is_active=True).order_by("-is_superuser", "pk").first()
        )
        self.user_name = (self.user.get_full_name() or self.user.username) if self.user else ""
        self.receipt = 0
        with transaction.atomic():
            category, _ = Category.objects.get_or_create(
                name=DEMO_CATEGORY, parent=None, defaults={"normalized_name": DEMO_CATEGORY.lower()}
            )
            self.product, _ = Product.all_objects.get_or_create(
                sku=DEMO_SKU,
                defaults={
                    "name": "Sample Item (demo)", "normalized_name": "sample item (demo)", "category": category,
                    "cost_price": D("0"), "selling_price": D("0"), "is_active": False,
                },
            )
            for n, (name, days, fields, history) in enumerate(SAMPLES, start=1):
                self.add_customer(n, name, days, fields, history)
        owing = Customer.objects.filter(notes__startswith=DEMO_NOTE, credit_balance__gt=0).count()
        self.stdout.write(self.style.SUCCESS(
            f"Added {len(SAMPLES)} sample customers ({owing} with a balance) and {self.receipt} sample sales. "
            "See Accounting > Customer Credit and Sales > Customer Logs. Remove with --remove."
        ))

    def at(self, days_ago, minute=0):
        day = timezone.localdate() - datetime.timedelta(days=days_ago)
        naive = datetime.datetime.combine(day, datetime.time(9, 30)) + datetime.timedelta(minutes=37 * minute)
        return timezone.make_aware(naive)

    def add_customer(self, n, name, days, fields, history):
        values = {key: (D(v) if key in ("credit_limit", "discount_percent") else v) for key, v in fields.items()}
        if "id_number" in values:
            values["id_number"] = f"DEMO-{n:04d}-{1000 + n * 37}"
        customer = Customer.objects.create(name=name, notes=NOTE, created_by=self.user, **values)
        registered = self.at(days)
        Customer.objects.filter(pk=customer.pk).update(created_at=registered)
        customer_log.record(customer, None, self.user, at=registered)
        for step, event in enumerate(history, start=1):
            kind, days_ago = event[0], event[1]
            when = self.at(days_ago, step)
            if kind == "edit":
                before = customer_log.snapshot(customer)
                for key, value in event[2].items():
                    setattr(customer, key, D(value) if key in ("credit_limit", "discount_percent") else value)
                customer.save()
                customer_log.record(customer, before, self.user, at=when)
            elif kind == "pay":
                amount = D(event[2])
                customer.credit_balance -= amount
                customer.save(update_fields=["credit_balance", "updated_at"])
                payment = CreditPayment.objects.create(
                    customer=customer, amount=amount, method=event[3], reference=event[4],
                    balance_after=customer.credit_balance, received_by=self.user, received_by_name=self.user_name,
                )
                CreditPayment.objects.filter(pk=payment.pk).update(created_at=when)
            else:
                on_credit = kind == "credit"
                amount = D(event[2])
                items = event[3] if on_credit else event[4]
                if on_credit:
                    customer.credit_balance += amount
                    customer.save(update_fields=["credit_balance", "updated_at"])
                self.add_sale(customer, when, amount, items, "CREDIT" if on_credit else event[3])

    def add_sale(self, customer, when, amount, items, method):
        self.receipt += 1
        on_credit = method == "CREDIT"
        sale = Sale.objects.create(
            receipt_number=f"{DEMO_RECEIPT_PREFIX}{timezone.localdate():%y%m%d}-{self.receipt:04d}",
            cashier=self.user, cashier_name=self.user_name, payment_method=method,
            payment_reference=None if method in ("CASH", "CREDIT") else f"DEMO-{timezone.localdate():%y%m%d}-{self.receipt:04d}",
            customer=customer, customer_name=customer.name, item_count=items,
            subtotal=amount, total=amount, amount_tendered=D("0") if on_credit else amount,
            credit_balance_after=customer.credit_balance if on_credit else None,
        )
        Sale.objects.filter(pk=sale.pk).update(created_at=when)
        SaleItem.objects.create(
            sale=sale, product=self.product, product_name=self.product.name, sku=self.product.sku,
            quantity=items, unit_price=(amount / items).quantize(D("0.01")), line_total=amount,
        )
