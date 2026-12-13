import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.inventory.context_processors import SESSION_KEY
from apps.inventory.low_stock import low_stock_rows, suggested_order
from apps.inventory.stock_fifo import receive_stock
from apps.notifications.models import Notification
from apps.sales.services import create_sale

from .helpers import make_product, make_supplier, make_user

TODAY = datetime.date.today()


def product_with_stock(qty, reorder, **extra):
    product = make_product(cost_price="10.00", reorder_level=reorder, **extra)
    if qty:
        receive_stock(product=product, quantity=qty, unit_cost=Decimal("10.00"), date_received=TODAY,
                      user=make_user(User.Roles.INVENTORY))
    product.refresh_from_db()
    return product


class LowStockRowsTests(TestCase):
    def test_suggested_order(self):
        self.assertEqual(suggested_order(on_hand=2, reorder_level=5, sold_recently=0), 8)   # up to 2 x reorder
        self.assertEqual(suggested_order(on_hand=2, reorder_level=5, sold_recently=30), 28)  # covers 30 days of sales
        self.assertEqual(suggested_order(on_hand=5, reorder_level=0, sold_recently=0), 1)

    def test_rows_only_low_products_out_of_stock_first(self):
        ok = product_with_stock(20, 5)
        low = product_with_stock(3, 5)
        out = product_with_stock(0, 2)
        rows = low_stock_rows()
        self.assertEqual([r["product"] for r in rows], [out, low])
        self.assertNotIn(ok, [r["product"] for r in rows])
        self.assertTrue(rows[0]["out"])

    def test_rows_use_recent_sales_and_last_delivery(self):
        supplier = make_supplier("Parts Inc")
        product = make_product(cost_price="10.00", reorder_level=5)
        receive_stock(product=product, quantity=12, unit_cost=Decimal("10.00"), date_received=TODAY,
                      user=make_user(User.Roles.INVENTORY), supplier=supplier)
        create_sale(cashier=make_user(User.Roles.CASHIER), lines=[(product.pk, 9)], payment_method="CASH",
                    amount_tendered=Decimal("10000"))
        row = low_stock_rows()[0]
        self.assertEqual((row["on_hand"], row["sold_30"], row["suggested"]), (3, 9, 7))
        self.assertEqual(row["last_batch"].supplier, supplier)


class LowStockPromptTests(TestCase):
    def setUp(self):
        self.low = product_with_stock(1, 5)

    def test_inventory_user_sees_pop_up_once_a_day(self):
        self.client.force_login(make_user(User.Roles.INVENTORY))
        first = self.client.get(reverse("dashboard:index"))
        self.assertContains(first, 'id="lowStockPrompt"')
        self.assertContains(first, self.low.name)
        self.assertContains(first, f"?receive=9")  # 2 x 5 - 1
        self.assertEqual(self.client.session[SESSION_KEY], timezone.localdate().isoformat())
        second = self.client.get(reverse("inventory:product_list"))
        self.assertNotContains(second, 'id="lowStockPrompt"')

    def test_shows_again_the_next_day(self):
        self.client.force_login(make_user(User.Roles.INVENTORY))
        session = self.client.session
        session[SESSION_KEY] = (timezone.localdate() - datetime.timedelta(days=1)).isoformat()
        session.save()
        self.assertContains(self.client.get(reverse("dashboard:index")), 'id="lowStockPrompt"')

    def test_no_pop_up_when_nothing_is_low(self):
        self.low.reorder_level = 0
        self.low.save()
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertNotContains(self.client.get(reverse("dashboard:index")), 'id="lowStockPrompt"')
        self.assertNotIn(SESSION_KEY, self.client.session)

    def test_other_roles_do_not_get_the_pop_up(self):
        for role in (User.Roles.ADMIN, User.Roles.OWNER, User.Roles.CASHIER, User.Roles.ACCOUNTING):
            self.client.force_login(make_user(role))
            self.assertNotContains(self.client.get(reverse("dashboard:index")), 'id="lowStockPrompt"', msg_prefix=role)


class LowStockPageTests(TestCase):
    def setUp(self):
        self.low = product_with_stock(2, 5, name="Brake Pad")
        self.out = product_with_stock(0, 1, name="Oil Filter")
        product_with_stock(50, 5, name="Spark Plug")

    def test_page_lists_and_filters(self):
        self.client.force_login(make_user(User.Roles.INVENTORY))
        resp = self.client.get(reverse("inventory:low_stock_list"))
        self.assertEqual([r["product"] for r in resp.context["rows"]], [self.out, self.low])
        self.assertEqual((resp.context["out_count"], resp.context["low_count"]), (1, 1))
        self.assertContains(resp, "Receive")
        self.assertNotContains(resp, "Spark Plug")
        out_only = self.client.get(reverse("inventory:low_stock_list"), {"show": "out"})
        self.assertEqual([r["product"] for r in out_only.context["rows"]], [self.out])
        search = self.client.get(reverse("inventory:low_stock_list"), {"q": "brake"})
        self.assertEqual([r["product"] for r in search.context["rows"]], [self.low])

    def test_sidebar_badge_and_access(self):
        self.client.force_login(make_user(User.Roles.ACCOUNTING))  # View products only
        resp = self.client.get(reverse("inventory:low_stock_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, "?receive=")  # cannot receive stock
        self.assertContains(resp, "Low Stock")
        self.client.force_login(make_user(User.Roles.CASHIER))
        self.assertEqual(self.client.get(reverse("inventory:low_stock_list")).status_code, 403)

    def test_receive_link_opens_receive_stock(self):
        self.client.force_login(make_user(User.Roles.INVENTORY))
        resp = self.client.get(reverse("inventory:product_detail", args=[self.low.pk]), {"receive": "8"})
        self.assertContains(resp, 'get("receive")')


class InventoryBellTests(TestCase):
    def test_inventory_in_charge_gets_low_stock_alerts(self):
        inventory = make_user(User.Roles.INVENTORY)
        cashier = make_user(User.Roles.CASHIER)
        product = product_with_stock(6, 5)
        create_sale(cashier=cashier, lines=[(product.pk, 2)], payment_method="CASH", amount_tendered=Decimal("1000"))
        note = Notification.objects.get(recipient=inventory)
        self.assertIn("Low stock", note.title)
        self.client.force_login(inventory)
        self.assertEqual(self.client.get(reverse("notifications:list")).status_code, 200)
        self.assertContains(self.client.get(reverse("dashboard:index")), "notif")
        # Only stock alerts: a sale notification is not sent to Inventory.
        self.assertFalse(Notification.objects.filter(recipient=inventory, category="SALE").exists())
