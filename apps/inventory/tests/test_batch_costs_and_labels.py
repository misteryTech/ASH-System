import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.cost_monitor import cost_monitor_counts, cost_monitor_rows, inventory_value, stock_cost_summary
from apps.inventory.models import InventoryActivityLog, StockBatch
from apps.inventory.stock_fifo import MovementType, consume_stock_fifo, receive_stock

from .helpers import make_product, make_user

TODAY = datetime.date.today()


def receive(product, user, qty, cost, days_ago=0):
    return receive_stock(
        product=product, quantity=qty, unit_cost=Decimal(cost),
        date_received=TODAY - datetime.timedelta(days=days_ago), user=user,
    )


class CostTrendTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.product = make_product(cost_price="10.00")  # selling price ₱99

    def test_badges_first_higher_lower_same(self):
        first = receive(self.product, self.user, 1, "10.00")
        higher = receive(self.product, self.user, 1, "12.00")
        lower = receive(self.product, self.user, 1, "11.00")
        same = receive(self.product, self.user, 1, "11.00")

        self.assertEqual([b.previous_unit_cost for b in (first, higher, lower, same)],
                         [None, Decimal("10.00"), Decimal("12.00"), Decimal("11.00")])
        self.assertEqual([b.cost_change for b in (first, higher, lower, same)], ["FIRST", "HIGHER", "LOWER", "SAME"])
        self.assertEqual(higher.cost_badge, ("▲ Higher", "bg-danger"))
        self.assertEqual(lower.cost_badge, ("▼ Lower", "bg-success"))
        self.assertEqual(higher.cost_change_percent, Decimal("20"))

    def test_previous_cost_is_the_previous_delivery_even_if_backdated(self):
        receive(self.product, self.user, 1, "10.00")
        backdated = receive(self.product, self.user, 1, "15.00", days_ago=30)
        self.assertEqual(backdated.previous_unit_cost, Decimal("10.00"))

    def test_receiving_is_blocked_when_selling_price_leaves_no_margin(self):
        with self.assertRaises(ValidationError) as ctx:
            receive(self.product, self.user, 1, "99.00")  # cost == selling price
        self.assertIn("unit_cost", ctx.exception.message_dict)
        with self.assertRaises(ValidationError):
            receive(self.product, self.user, 1, "120.00")
        self.assertFalse(StockBatch.objects.exists())

    def test_margins_average_cost_and_lowest_open_batch(self):
        a = receive(self.product, self.user, 2, "10.00", days_ago=5)
        b = receive(self.product, self.user, 2, "8.00", days_ago=2)
        receive(self.product, self.user, 4, "20.00")
        self.assertEqual(a.margin, Decimal("89.00"))

        summary = stock_cost_summary(self.product)
        # (2×10 + 2×8 + 4×20) / 8 = 116 / 8 = 14.50
        self.assertEqual(summary["average_cost"], Decimal("14.50"))
        self.assertEqual(summary["value"], Decimal("116.00"))
        self.assertEqual(summary["lowest_open_batch_id"], b.id)

        consume_stock_fifo(self.product, 4, MovementType.SALE, user=self.user)  # uses up a and b
        summary = stock_cost_summary(self.product)
        self.assertEqual(summary["average_cost"], Decimal("20.00"))
        self.assertIsNone(summary["lowest_open_batch_id"])  # only one open batch left
        self.assertEqual(inventory_value(), Decimal("80.00"))


@override_settings(LOW_MARGIN_PERCENT=10)
class CostMonitorTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.up = make_product(name="Cost Up")
        receive(self.up, self.user, 1, "10.00")
        receive(self.up, self.user, 1, "12.00")
        self.down = make_product(name="Cost Down")
        receive(self.down, self.user, 1, "12.00")
        receive(self.down, self.user, 1, "10.00")
        self.thin = make_product(name="Thin Margin")  # selling ₱99, cost ₱95 → 4% margin
        receive(self.thin, self.user, 1, "95.00")
        self.steady = make_product(name="Steady")
        receive(self.steady, self.user, 1, "10.00")

    def test_rows_and_counts(self):
        rows = {r["product"].pk: r for r in cost_monitor_rows()}
        self.assertEqual(rows[self.up.pk]["change"], "HIGHER")
        self.assertEqual(rows[self.up.pk]["change_amount"], Decimal("2.00"))
        self.assertEqual(rows[self.down.pk]["change"], "LOWER")
        self.assertTrue(rows[self.thin.pk]["low_margin"])
        self.assertFalse(rows[self.steady.pk]["low_margin"])
        self.assertEqual(cost_monitor_counts(), {"cost_up": 1, "cost_down": 1, "low_margin": 1})

    def test_page_access_and_filters(self):
        url = reverse("inventory:cost_monitor")
        for role in (User.Roles.ADMIN, User.Roles.OWNER):
            with self.subTest(role=role):
                self.client.force_login(make_user(role))
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200)
                self.assertContains(resp, "Cost Up")
                self.assertContains(resp, "Thin Margin")
                self.assertNotContains(resp, "Steady")  # default view = needs attention only
        self.assertContains(self.client.get(url, {"show": "all"}), "Steady")
        self.assertNotContains(self.client.get(url, {"show": "down"}), "Cost Up")
        for role in (User.Roles.INVENTORY, User.Roles.ACCOUNTING, User.Roles.CASHIER):
            with self.subTest(role=role):
                self.client.force_login(make_user(role))
                self.assertEqual(self.client.get(url).status_code, 403)

    def test_dashboard_cards(self):
        self.client.force_login(make_user(User.Roles.OWNER))
        resp = self.client.get(reverse("dashboard:index"))
        self.assertEqual(resp.context["cost_counts"], {"cost_up": 1, "cost_down": 1, "low_margin": 1})
        self.assertContains(resp, "Stock Value")
        self.client.force_login(make_user(User.Roles.INVENTORY))
        resp = self.client.get(reverse("dashboard:index"))
        self.assertContains(resp, "Cost Went Up")
        self.assertContains(resp, "Low Margin")


class BatchLabelTests(TestCase):
    def setUp(self):
        self.user = make_user(User.Roles.INVENTORY)
        self.product = make_product(cost_price="1250.00", selling_price=Decimal("2000.00"))
        self.batch = receive(self.product, self.user, 3, "1250.00")
        self.client.force_login(self.user)

    def test_batch_label_keeps_its_own_cost_code_after_product_cost_rises(self):
        self.product.cost_price = Decimal("1500.00")
        self.product.save()
        resp = self.client.get(reverse("inventory:stock_batch_labels_print", args=[self.batch.pk]), {"qty": 2})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["labels"]), 2)
        self.assertContains(resp, "ruxe")             # batch cost ₱1,250
        self.assertNotContains(resp, "ruxe" + "e")    # not ₱12,500 by accident
        self.assertNotContains(resp, ">rxee<")        # product's new cost ₱1,500 is not printed
        self.assertContains(resp, self.batch.batch_number)
        self.assertContains(resp, reverse("inventory:product_barcode_image", args=[self.product.pk]))

        log = InventoryActivityLog.objects.filter(action=InventoryActivityLog.Action.BARCODE_PRINTED).get()
        self.assertEqual((log.reference_type, log.reference_id, log.quantity_changed), ("BATCH", self.batch.batch_number, 2))

    def test_bulk_print_from_incoming_log(self):
        second = receive(self.product, self.user, 1, "1300.00")
        resp = self.client.post(
            reverse("inventory:stock_batch_labels_bulk_print"),
            {f"qty_{self.batch.pk}": "2", f"qty_{second.pk}": "1"},
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["labels"]), 3)
        self.assertContains(resp, "ruxe")   # ₱1,250
        self.assertContains(resp, "rbee")   # ₱1,300
        self.assertEqual(
            InventoryActivityLog.objects.filter(action=InventoryActivityLog.Action.BARCODE_PRINTED).count(), 2
        )

    def test_receive_redirects_with_print_offer(self):
        resp = self.client.post(
            reverse("inventory:product_add_stock", args=[self.product.pk]),
            {"quantity": 4, "unit_cost": "1200.00", "date_received": TODAY.isoformat()},
            follow=True,
        )
        new_batch = StockBatch.objects.latest("id")
        self.assertContains(resp, "Print Batch Labels")
        self.assertContains(resp, reverse("inventory:stock_batch_labels_print", args=[new_batch.pk]))
        self.assertContains(resp, "▼ Lower")

    def test_receive_form_rejects_no_margin(self):
        resp = self.client.post(
            reverse("inventory:product_add_stock", args=[self.product.pk]),
            {"quantity": 1, "unit_cost": "2000.00", "date_received": TODAY.isoformat()},
            follow=True,
        )
        self.assertContains(resp, "leaves no margin")
        self.assertEqual(StockBatch.objects.count(), 1)

    def test_accounting_cannot_print_batch_labels(self):
        self.client.force_login(make_user(User.Roles.ACCOUNTING))
        resp = self.client.get(reverse("inventory:stock_batch_labels_print", args=[self.batch.pk]))
        self.assertEqual(resp.status_code, 403)

    def test_product_labels_still_work(self):
        resp = self.client.get(reverse("inventory:product_barcode_print", args=[self.product.pk]), {"qty": 1})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "ruxe")  # product cost ₱1,250
