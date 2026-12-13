import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.models import InventoryActivityLog, StockBatch
from apps.inventory.stock_fifo import MovementType, consume_stock_fifo, receive_stock
from apps.inventory.utils import label_barcode_value

from .helpers import make_product, make_user

TODAY = datetime.date.today()


def receive(product, user, qty, cost="50.00"):
    return receive_stock(product=product, quantity=qty, unit_cost=Decimal(cost), date_received=TODAY, user=user)


class BatchLabelRuleTests(TestCase):
    def setUp(self):
        self.user = make_user(User.Roles.INVENTORY)
        self.product = make_product(sku="OIL-1", cost_price="50.00", selling_price=Decimal("100.00"))
        self.batch = receive(self.product, self.user, 5)
        self.client.force_login(self.user)

    def print_labels(self, batch, qty):
        return self.client.post(reverse("inventory:stock_batch_labels_print", args=[batch.pk]), {"qty": qty})

    def test_cannot_print_more_labels_than_units_received(self):
        self.assertEqual(self.print_labels(self.batch, 3).status_code, 200)
        resp = self.print_labels(self.batch, 3)  # only 2 left
        self.assertRedirects(resp, reverse("inventory:stock_batch_detail", args=[self.batch.pk]), fetch_redirect_response=False)
        self.assertEqual(self.print_labels(self.batch, 2).status_code, 200)
        self.batch.refresh_from_db()
        self.assertEqual((self.batch.labels_printed, self.batch.labels_available), (5, 0))
        resp = self.client.post(
            reverse("inventory:stock_batch_labels_print", args=[self.batch.pk]), {"qty": 1}, follow=True
        )
        self.assertContains(resp, "already printed all 5")
        self.assertEqual(
            InventoryActivityLog.objects.filter(action=InventoryActivityLog.Action.BARCODE_PRINTED).count(), 2
        )

    def test_get_does_not_print(self):
        resp = self.client.get(reverse("inventory:stock_batch_labels_print", args=[self.batch.pk]), {"qty": 5})
        self.assertEqual(resp.status_code, 302)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.labels_printed, 0)

    def test_price_is_fixed_per_batch_at_first_print(self):
        self.print_labels(self.batch, 2)
        self.product.selling_price = Decimal("120.00")
        self.product.save()
        new_batch = receive(self.product, self.user, 4)

        old = self.print_labels(self.batch, 1)    # old stock keeps its old price
        new = self.print_labels(new_batch, 1)     # new delivery gets today's price
        self.assertContains(old, "₱100.00")
        self.assertNotContains(old, "₱120.00")
        self.assertContains(new, "₱120.00")
        self.assertContains(old, reverse("inventory:stock_batch_barcode_image", args=[self.batch.pk]))

        self.batch.refresh_from_db()
        new_batch.refresh_from_db()
        self.assertEqual((self.batch.label_price, new_batch.label_price), (Decimal("100.00"), Decimal("120.00")))
        self.assertTrue(self.batch.label_price_outdated)
        self.assertFalse(new_batch.label_price_outdated)

    def test_batch_barcode_carries_the_batch_price(self):
        self.print_labels(self.batch, 1)
        self.product.selling_price = Decimal("120.00")
        self.product.save()
        resp = self.client.get(reverse("inventory:stock_batch_barcode_image", args=[self.batch.pk]))
        self.assertEqual(resp["Content-Type"], "image/png")
        from apps.inventory.utils import generate_barcode_png

        self.assertEqual(resp.content, generate_barcode_png(label_barcode_value(self.product, Decimal("100.00"))))

    def test_incoming_stock_has_no_bulk_printing(self):
        resp = self.client.get(reverse("inventory:stock_incoming_list"))
        self.assertNotContains(resp, "Print Selected Labels")
        self.assertContains(resp, reverse("inventory:stock_batch_detail", args=[self.batch.pk]) + "?labels=1")
        self.assertContains(resp, "0/5")

    def test_batch_page_shows_label_status(self):
        self.print_labels(self.batch, 5)
        resp = self.client.get(reverse("inventory:stock_batch_detail", args=[self.batch.pk]))
        self.assertContains(resp, "5 of 5")
        self.assertContains(resp, "All labels for this batch have been printed")
        self.assertNotContains(resp, "Reprint Labels")  # Inventory In-Charge cannot reprint
        self.assertContains(resp, 'id="labelsModal"')
        self.assertContains(resp, "No labels printed for this batch yet.", count=0)
        self.assertEqual(resp.context["labels"]["printed"], 5)
        self.assertFalse(resp.context["open_labels"])
        resp = self.client.get(reverse("inventory:stock_batch_detail", args=[self.batch.pk]), {"labels": "1"})
        self.assertTrue(resp.context["open_labels"])


class ReprintTests(TestCase):
    def setUp(self):
        clerk = make_user(User.Roles.INVENTORY)
        self.product = make_product(sku="OIL-2", cost_price="50.00", selling_price=Decimal("100.00"))
        self.batch = receive(self.product, clerk, 5)
        self.client.force_login(clerk)
        self.client.post(reverse("inventory:stock_batch_labels_print", args=[self.batch.pk]), {"qty": 5})
        consume_stock_fifo(product=self.product, quantity=2, movement_type=MovementType.SALE, user=clerk)
        self.batch.refresh_from_db()
        self.url = reverse("inventory:stock_batch_labels_reprint", args=[self.batch.pk])

    def test_inventory_in_charge_cannot_reprint(self):
        self.assertEqual(self.client.post(self.url, {"qty": 1, "reason": "torn"}).status_code, 403)

    def test_owner_reprints_with_reason_up_to_stock_left(self):
        self.client.force_login(make_user(User.Roles.OWNER))
        resp = self.client.post(self.url, {"qty": 1, "reason": ""}, follow=True)
        self.assertContains(resp, "Give a reason")
        resp = self.client.post(self.url, {"qty": 4, "reason": "torn"}, follow=True)  # only 3 in stock
        self.assertContains(resp, "only 3 unit(s) in stock")

        resp = self.client.post(self.url, {"qty": 3, "reason": "stickers torn", "price": "batch"})
        self.assertEqual(len(resp.context["labels"]), 3)
        self.assertContains(resp, "₱100.00")
        log = InventoryActivityLog.objects.get(action=InventoryActivityLog.Action.LABELS_REPRINTED)
        self.assertIn("stickers torn", log.remarks)
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.labels_printed, 5)  # reprints don't reopen the normal allowance

    def test_relabel_at_current_price(self):
        self.product.selling_price = Decimal("130.00")
        self.product.save()
        self.client.force_login(make_user(User.Roles.ADMIN))
        page = self.client.get(reverse("inventory:stock_batch_detail", args=[self.batch.pk]))
        self.assertContains(page, "The stickers on this batch show <strong>₱100.00</strong>")
        self.assertContains(page, "Current price ₱130.00 (relabel)")

        resp = self.client.post(self.url, {"qty": 3, "reason": "price changed", "price": "current"})
        self.assertContains(resp, "₱130.00")
        self.batch.refresh_from_db()
        self.assertEqual(self.batch.label_price, Decimal("130.00"))
        self.assertFalse(self.batch.label_price_outdated)
        log = InventoryActivityLog.objects.get(action=InventoryActivityLog.Action.LABELS_REPRINTED)
        self.assertEqual((log.previous_value, log.new_value), ("100.00", "130.00"))
        self.assertIn("relabelled", log.remarks)


class ProductPagesTests(TestCase):
    def test_no_product_wide_print_buttons(self):
        product = make_product(sku="OIL-3")
        self.client.force_login(make_user(User.Roles.INVENTORY))
        detail = self.client.get(reverse("inventory:product_detail", args=[product.pk]))
        listing = self.client.get(reverse("inventory:product_list"))
        for resp in (detail, listing):
            self.assertNotContains(resp, reverse("inventory:product_barcode_print", args=[product.pk]))
            self.assertNotContains(resp, reverse("inventory:barcode_bulk_select"))


class LabelsWindowTests(TestCase):
    def test_window_counts_reprints(self):
        clerk = make_user(User.Roles.INVENTORY)
        product = make_product(sku="OIL-4", cost_price="50.00", selling_price=Decimal("100.00"))
        batch = receive(product, clerk, 4)
        self.client.force_login(clerk)
        self.client.post(reverse("inventory:stock_batch_labels_print", args=[batch.pk]), {"qty": 4})

        self.client.force_login(make_user(User.Roles.OWNER))
        url = reverse("inventory:stock_batch_labels_reprint", args=[batch.pk])
        self.client.post(url, {"qty": 2, "reason": "stickers torn", "price": "batch"})
        product.selling_price = Decimal("110.00")
        product.save()
        self.client.post(url, {"qty": 3, "reason": "price changed", "price": "current"})

        resp = self.client.get(reverse("inventory:stock_batch_detail", args=[batch.pk]))
        labels = resp.context["labels"]
        self.assertEqual(
            (labels["printed"], labels["reprinted"], labels["reprint_count"], labels["relabelled"], labels["total"]),
            (4, 5, 2, 3, 9),
        )
        self.assertEqual([e["kind"] for e in labels["entries"]], ["Relabel", "Reprint", "Printed"])
        self.assertEqual(labels["entries"][0]["reason"], "price changed")
        self.assertEqual(labels["entries"][2]["price"], Decimal("100.00"))
        self.assertContains(resp, "2 times")
        self.assertContains(resp, "stickers torn")
