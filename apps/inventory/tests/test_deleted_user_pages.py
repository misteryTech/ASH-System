import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.services import save_product_with_price_history
from apps.inventory.stock_fifo import MovementType, consume_stock_fifo, receive_stock

from .helpers import make_product, make_user


class DeletedUserPagesTests(TestCase):
    """Pages that show "done by" must still load after that user is deleted
    (their records keep a NULL user)."""

    def setUp(self):
        worker = make_user(User.Roles.INVENTORY)
        self.product = make_product(created_by=worker)
        self.batch = receive_stock(
            product=self.product, quantity=10, unit_cost=Decimal("10.00"),
            date_received=datetime.date.today(), user=worker,
        )
        consume_stock_fifo(self.product, 2, MovementType.ADJUSTMENT, user=worker)
        self.product.selling_price = Decimal("120.00")
        save_product_with_price_history(self.product, worker, price_snapshot_before={"selling_price": Decimal("99.00")})
        worker.delete()

    def assert_pages_load(self, viewer, urls):
        self.client.force_login(viewer)
        for url in urls:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, url)
            self.assertContains(resp, "—")

    def test_admin_pages(self):
        self.assert_pages_load(make_user(User.Roles.ADMIN), [
            reverse("inventory:activity_log_list"),
            reverse("inventory:product_detail", args=[self.product.pk]),
            reverse("inventory:stock_batch_detail", args=[self.batch.pk]),
            reverse("inventory:stock_incoming_list"),
        ])

    def test_business_overview(self):
        for role in (User.Roles.OWNER, User.Roles.CEO):
            self.assert_pages_load(make_user(role), [reverse("dashboard:index")])
