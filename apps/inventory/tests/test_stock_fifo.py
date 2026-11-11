import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.test import TestCase

from apps.inventory.models import BatchConsumption, InventoryActivityLog, StockBatch
from apps.inventory.stock_fifo import (
    InsufficientStock,
    MovementType,
    consume_from_batch,
    consume_stock_fifo,
    receive_stock,
)

from .helpers import make_product, make_supplier, make_user

TODAY = datetime.date.today()


def receive(product, user, qty, cost, days_ago=0, **extra):
    return receive_stock(
        product=product,
        quantity=qty,
        unit_cost=Decimal(cost),
        date_received=TODAY - datetime.timedelta(days=days_ago),
        user=user,
        **extra,
    )


class StockFifoTestCase(TestCase):
    def setUp(self):
        self.user = make_user()
        self.product = make_product()

    def assertOnHandMatchesBatches(self, product=None):
        product = product or self.product
        product.refresh_from_db()
        batch_total = product.batches.aggregate(t=Sum("quantity_remaining"))["t"] or 0
        self.assertEqual(product.quantity_on_hand, batch_total)


class ReceiveStockTests(StockFifoTestCase):
    def test_receiving_creates_one_batch_and_updates_stock(self):
        supplier = make_supplier()
        batch = receive(self.product, self.user, 5, "10.00", supplier=supplier, invoice_number="DR-1001")

        self.assertEqual(StockBatch.objects.count(), 1)
        self.assertEqual(batch.quantity_received, 5)
        self.assertEqual(batch.quantity_remaining, 5)
        self.assertEqual(batch.supplier, supplier)
        self.assertEqual(batch.received_by, self.user)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity_on_hand, 5)

        log = InventoryActivityLog.objects.get(action=InventoryActivityLog.Action.STOCK_ADDED)
        self.assertEqual((log.quantity_before, log.quantity_changed, log.quantity_after), (0, 5, 5))
        self.assertEqual(log.reference_id, batch.batch_number)
        self.assertIn("DR-1001", log.remarks)
        self.assertIn("Acme Parts", log.remarks)

    def test_batch_numbers_increment_per_day(self):
        first = receive(self.product, self.user, 1, "10.00")
        second = receive(self.product, self.user, 1, "10.00")
        stem = f"BATCH-{TODAY:%Y%m%d}-"
        self.assertEqual(first.batch_number, f"{stem}000001")
        self.assertEqual(second.batch_number, f"{stem}000002")

        other_day = receive(self.product, self.user, 1, "10.00", days_ago=3)
        self.assertEqual(other_day.batch_number, f"BATCH-{TODAY - datetime.timedelta(days=3):%Y%m%d}-000001")

    def test_future_date_received_is_rejected(self):
        with self.assertRaises(ValidationError):
            receive(self.product, self.user, 5, "10.00", days_ago=-1)
        self.assertEqual(StockBatch.objects.count(), 0)

    def test_expiry_before_date_received_is_rejected(self):
        with self.assertRaises(ValidationError):
            receive(self.product, self.user, 5, "10.00", expiry_date=TODAY - datetime.timedelta(days=1))
        self.assertEqual(StockBatch.objects.count(), 0)

    def test_zero_quantity_is_rejected(self):
        with self.assertRaises(ValidationError):
            receive(self.product, self.user, 0, "10.00")


class ConsumeStockFifoTests(StockFifoTestCase):
    def test_oldest_batch_first_and_backdated_counts_as_older(self):
        # Recorded first but received today ...
        newer = receive(self.product, self.user, 5, "12.00")
        # ... recorded second but backdated, so it is the OLDER batch.
        older = receive(self.product, self.user, 3, "10.00", days_ago=5)

        cost = consume_stock_fifo(self.product, 4, MovementType.SALE, reference="OR-0001", user=self.user)

        # 3 units @ ₱10 from the backdated batch + 1 unit @ ₱12 = ₱42
        self.assertEqual(cost, Decimal("42.00"))
        older.refresh_from_db()
        newer.refresh_from_db()
        self.assertEqual(older.quantity_remaining, 0)
        self.assertEqual(newer.quantity_remaining, 4)

        rows = list(BatchConsumption.objects.order_by("id"))
        self.assertEqual([(r.batch_id, r.quantity, r.unit_cost) for r in rows],
                         [(older.id, 3, Decimal("10.00")), (newer.id, 1, Decimal("12.00"))])
        self.assertTrue(all(r.reference == "OR-0001" and r.movement_type == MovementType.SALE for r in rows))

        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity_on_hand, 4)
        log = InventoryActivityLog.objects.get(action=InventoryActivityLog.Action.STOCK_DEDUCTED)
        self.assertEqual((log.quantity_before, log.quantity_changed, log.quantity_after), (8, -4, 4))
        self.assertIn(older.batch_number, log.remarks)
        self.assertIn("₱42.00", log.remarks)

    def test_same_date_uses_creation_order(self):
        first = receive(self.product, self.user, 2, "10.00")
        second = receive(self.product, self.user, 2, "20.00")
        cost = consume_stock_fifo(self.product, 3, MovementType.ADJUSTMENT, user=self.user)
        self.assertEqual(cost, Decimal("40.00"))  # 2×10 + 1×20
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual((first.quantity_remaining, second.quantity_remaining), (0, 1))

    def test_insufficient_stock_raises_and_changes_nothing(self):
        batch = receive(self.product, self.user, 3, "10.00")
        logs_before = InventoryActivityLog.objects.count()

        with self.assertRaises(InsufficientStock) as ctx:
            consume_stock_fifo(self.product, 5, MovementType.SALE, user=self.user)

        self.assertEqual((ctx.exception.requested, ctx.exception.available), (5, 3))
        batch.refresh_from_db()
        self.product.refresh_from_db()
        self.assertEqual(batch.quantity_remaining, 3)
        self.assertEqual(self.product.quantity_on_hand, 3)
        self.assertEqual(BatchConsumption.objects.count(), 0)
        self.assertEqual(InventoryActivityLog.objects.count(), logs_before)


class ConsumeFromBatchTests(StockFifoTestCase):
    def test_reduces_only_that_batch(self):
        older = receive(self.product, self.user, 4, "10.00", days_ago=2)
        newer = receive(self.product, self.user, 4, "15.00")

        cost = consume_from_batch(newer, 2, MovementType.DAMAGED, reference="DMG-1", user=self.user)

        self.assertEqual(cost, Decimal("30.00"))
        older.refresh_from_db()
        newer.refresh_from_db()
        self.assertEqual(older.quantity_remaining, 4)
        self.assertEqual(newer.quantity_remaining, 2)
        self.assertOnHandMatchesBatches()
        self.assertTrue(InventoryActivityLog.objects.filter(action=InventoryActivityLog.Action.STOCK_DAMAGED).exists())

    def test_more_than_batch_has_raises_and_changes_nothing(self):
        batch = receive(self.product, self.user, 2, "10.00")
        with self.assertRaises(InsufficientStock):
            consume_from_batch(batch, 3, MovementType.EXPIRED, user=self.user)
        batch.refresh_from_db()
        self.assertEqual(batch.quantity_remaining, 2)
        self.assertEqual(BatchConsumption.objects.count(), 0)

    def test_sale_is_not_allowed_from_a_specific_batch(self):
        batch = receive(self.product, self.user, 2, "10.00")
        with self.assertRaises(ValueError):
            consume_from_batch(batch, 1, MovementType.SALE, user=self.user)


class InvariantTests(StockFifoTestCase):
    def test_on_hand_always_equals_sum_of_remaining(self):
        receive(self.product, self.user, 10, "10.00", days_ago=10)
        self.assertOnHandMatchesBatches()
        b2 = receive(self.product, self.user, 6, "11.00", days_ago=3)
        self.assertOnHandMatchesBatches()
        consume_stock_fifo(self.product, 12, MovementType.SALE, user=self.user)
        self.assertOnHandMatchesBatches()
        consume_from_batch(b2, 1, MovementType.RETURN_TO_SUPPLIER, user=self.user)
        self.assertOnHandMatchesBatches()
        receive(self.product, self.user, 2, "9.00")
        self.assertOnHandMatchesBatches()
        consume_stock_fifo(self.product, 5, MovementType.ADJUSTMENT, user=self.user)
        self.assertOnHandMatchesBatches()
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity_on_hand, 0)

    def test_pre_fifo_stock_becomes_an_opening_batch(self):
        legacy = make_product(cost_price="7.50", quantity_on_hand=4)  # stock that existed before batches
        receive(legacy, self.user, 2, "8.00")

        opening = legacy.batches.get(is_opening_balance=True)
        self.assertTrue(opening.batch_number.startswith("OPEN-"))
        self.assertEqual((opening.quantity_received, opening.unit_cost), (4, Decimal("7.50")))
        self.assertOnHandMatchesBatches(legacy)
        legacy.refresh_from_db()
        self.assertEqual(legacy.quantity_on_hand, 6)
