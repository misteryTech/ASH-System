import datetime
from itertools import groupby

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_date

from apps.accounting import services
from apps.accounting.models import AccountingError, AccountingSettings, JournalEntry
from apps.inventory.models import BatchConsumption, StockBatch
from apps.sales.customer_log import DEMO_NOTE, DEMO_RECEIPT_PREFIX
from apps.sales.models import CreditPayment, Sale

Source = JournalEntry.SourceType


class Command(BaseCommand):
    help = (
        "Create journal entries for past sales, credit payments, received stock and stock losses from a date. "
        "Safe to run again: anything already in the books is skipped, never duplicated."
    )

    def add_arguments(self, parser):
        parser.add_argument("--from", dest="date_from", required=True, help="First date to include (YYYY-MM-DD).")
        parser.add_argument(
            "--stock-terms", choices=["paid", "account"], default="paid",
            help="How past deliveries were paid: 'paid' credits Cash on Hand (default), 'account' credits "
                 "Accounts Payable and creates supplier bills.",
        )
        parser.add_argument("--dry-run", action="store_true", help="Count what would be created without saving.")

    def handle(self, *args, date_from, stock_terms, dry_run, **options):
        start = parse_date(date_from or "")
        if start is None:
            raise CommandError("--from must be a date like 2026-01-01.")
        try:
            AccountingSettings.load()
        except AccountingError as exc:
            raise CommandError(str(exc))
        since = timezone.make_aware(datetime.datetime.combine(start, datetime.time.min))
        terms = services.PaymentTerms.ON_ACCOUNT if stock_terms == "account" else services.PaymentTerms.PAID
        self.dry_run = dry_run
        self.summary = {}

        # Demo data (manage.py demo_customers) is never posted to the books.
        sales = Sale.objects.filter(created_at__gte=since).exclude(receipt_number__startswith=DEMO_RECEIPT_PREFIX)
        for sale in sales.order_by("created_at", "id"):
            self._post("Sales", Source.SALE, sale.pk, sale.receipt_number, lambda s=sale: services.post_sale(s))

        payments = CreditPayment.objects.filter(created_at__gte=since).exclude(customer__notes__startswith=DEMO_NOTE)
        for payment in payments.select_related("customer").order_by("created_at", "id"):
            self._post("Credit payments", Source.CREDIT_PAYMENT, payment.pk, f"payment #{payment.pk}",
                       lambda p=payment: services.post_credit_payment(p))

        batches = StockBatch.objects.filter(date_received__gte=start, is_opening_balance=False).select_related("product", "supplier")
        for batch in batches.order_by("date_received", "id"):
            batch_terms = terms if batch.supplier_id else services.PaymentTerms.PAID
            self._post("Stock received", Source.STOCK_RECEIPT, batch.pk, batch.batch_number,
                       lambda b=batch, t=batch_terms: services.post_stock_receipt(b, payment_terms=t))

        # Non-sale movements: rows written by one call share product, type,
        # reference and (to the second) time; the entry is keyed on the first row.
        rows = (
            BatchConsumption.objects.filter(created_at__gte=since).exclude(movement_type=BatchConsumption.MovementType.SALE)
            .select_related("batch", "product").order_by("created_at", "id")
        )
        key = lambda r: (r.product_id, r.movement_type, r.reference, r.created_at.replace(microsecond=0))
        for _, group in groupby(rows, key=key):
            group = list(group)
            self._post("Stock losses", Source.STOCK_LOSS, group[0].pk, f"{group[0].get_movement_type_display()} #{group[0].pk}",
                       lambda g=group: services.post_stock_loss(g))

        self.stdout.write(f"Backfill from {start:%Y-%m-%d}{' (dry run: nothing saved)' if dry_run else ''}:")
        for label, counts in self.summary.items():
            self.stdout.write(
                f"  {label}: {counts['created']} created, {counts['skipped']} already in the books, "
                f"{counts['nothing']} with nothing to post, {counts['failed']} failed"
            )
        failed = sum(c["failed"] for c in self.summary.values())
        if failed:
            self.stdout.write(self.style.WARNING(f"{failed} item(s) failed; see the messages above."))
        else:
            self.stdout.write(self.style.SUCCESS("Done."))

    def _post(self, label, source_type, source_id, name, post):
        counts = self.summary.setdefault(label, {"created": 0, "skipped": 0, "nothing": 0, "failed": 0})
        if services.existing_entry(source_type, source_id) is not None:
            counts["skipped"] += 1
            return
        if self.dry_run:
            counts["created"] += 1
            return
        try:
            entry = post()
        except AccountingError as exc:
            counts["failed"] += 1
            self.stderr.write(f"  {label} {name}: {exc}")
            return
        counts["created" if entry is not None else "nothing"] += 1
