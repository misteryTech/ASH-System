import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.models import StockBatch
from apps.inventory.stock_fifo import MovementType, consume_stock_fifo, receive_stock

from .helpers import make_product, make_supplier, make_user

ALLOWED = [User.Roles.ADMIN, User.Roles.OWNER, User.Roles.INVENTORY]
DENIED = [User.Roles.ACCOUNTING, User.Roles.CASHIER]


class IncomingStockViewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.receiver = make_user(User.Roles.INVENTORY)
        cls.product = make_product()
        cls.batch = receive_stock(
            product=cls.product, quantity=5, unit_cost=Decimal("10.00"),
            date_received=datetime.date.today(), user=cls.receiver,
            supplier=make_supplier(), invoice_number="DR-555",
        )
        consume_stock_fifo(cls.product, 2, MovementType.SALE, reference="OR-9", user=cls.receiver)

    def login(self, role):
        self.client.force_login(make_user(role))

    def test_allowed_roles_can_open_list_and_detail(self):
        for role in ALLOWED:
            with self.subTest(role=role):
                self.login(role)
                list_resp = self.client.get(reverse("inventory:stock_incoming_list"))
                self.assertEqual(list_resp.status_code, 200)
                self.assertContains(list_resp, self.batch.batch_number)
                self.assertContains(list_resp, "Incoming Stock")  # sidebar item

                detail_resp = self.client.get(reverse("inventory:stock_batch_detail", args=[self.batch.pk]))
                self.assertEqual(detail_resp.status_code, 200)
                self.assertContains(detail_resp, "OR-9")
                self.assertContains(detail_resp, "₱20.00")  # 2 × ₱10 taken

    def test_other_roles_get_403(self):
        for role in DENIED:
            with self.subTest(role=role):
                self.login(role)
                self.assertEqual(self.client.get(reverse("inventory:stock_incoming_list")).status_code, 403)
                self.assertEqual(
                    self.client.get(reverse("inventory:stock_batch_detail", args=[self.batch.pk])).status_code, 403
                )

    def test_filters(self):
        self.login(User.Roles.ADMIN)
        url = reverse("inventory:stock_incoming_list")
        self.assertContains(self.client.get(url, {"q": "DR-555"}), self.batch.batch_number)
        self.assertNotContains(self.client.get(url, {"q": "no-such-thing"}), self.batch.batch_number)
        self.assertContains(self.client.get(url, {"status": "open"}), self.batch.batch_number)
        self.assertNotContains(self.client.get(url, {"status": "depleted"}), self.batch.batch_number)
        self.assertContains(self.client.get(url, {"quick": "today"}), self.batch.batch_number)

    def test_pagination_keeps_filters(self):
        for _ in range(26):
            receive_stock(product=self.product, quantity=1, unit_cost=Decimal("1.00"),
                          date_received=datetime.date.today(), user=self.receiver)
        self.login(User.Roles.ADMIN)
        resp = self.client.get(reverse("inventory:stock_incoming_list"), {"status": "open"})
        self.assertEqual(len(resp.context["page_obj"]), 25)
        self.assertContains(resp, "?status=open&amp;page=2")


class ReceiveStockViewTests(TestCase):
    def setUp(self):
        self.product = make_product(cost_price="10.00")
        self.url = reverse("inventory:product_add_stock", args=[self.product.pk])
        self.data = {"quantity": 3, "unit_cost": "11.50", "date_received": datetime.date.today().isoformat()}

    def test_inventory_and_admin_can_receive(self):
        for role in (User.Roles.ADMIN, User.Roles.INVENTORY):
            with self.subTest(role=role):
                self.client.force_login(make_user(role))
                self.client.post(self.url, self.data)
        self.assertEqual(StockBatch.objects.filter(product=self.product).count(), 2)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity_on_hand, 6)

    def test_other_roles_cannot_receive(self):
        for role in (User.Roles.OWNER, User.Roles.ACCOUNTING, User.Roles.CASHIER):
            with self.subTest(role=role):
                self.client.force_login(make_user(role))
                self.assertEqual(self.client.post(self.url, self.data).status_code, 403)
        self.assertFalse(StockBatch.objects.exists())

    def test_product_detail_shows_batches_tab_and_receive_form(self):
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.client.post(self.url, self.data)
        resp = self.client.get(reverse("inventory:product_detail", args=[self.product.pk]))
        self.assertContains(resp, "Batches")
        self.assertContains(resp, "Receive Stock")
        self.assertContains(resp, StockBatch.objects.get().batch_number)
