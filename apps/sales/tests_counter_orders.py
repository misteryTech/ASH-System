import datetime
import json
from decimal import Decimal

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.inventory.tests.helpers import make_product, make_user

from . import counter_orders
from .models import CounterOrder, Sale
from .tests import stocked_product

D = Decimal


def cart(*lines):
    return json.dumps([{"id": p.pk, "qty": q} for p, q in lines])


class ShopPageTests(TestCase):
    def setUp(self):
        self.pad = stocked_product(qty=5, name="Brake Pad Front", price="450.00", cost="123.45")
        self.oil = make_product(name="Engine Oil 1L", selling_price=D("300.00"))  # no stock
        make_product(name="Hidden Inactive", selling_price=D("50"), is_active=False)
        make_product(name="No Price Yet", selling_price=D("0"))

    def test_front_page_is_public_shop(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200)
        names = [p["name"] for p in resp.context["products_data"]]
        self.assertIn("Brake Pad Front", names)
        self.assertIn("Engine Oil 1L", names)
        self.assertNotIn("Hidden Inactive", names)
        self.assertNotIn("No Price Yet", names)
        statuses = {p["name"]: p["status"] for p in resp.context["products_data"]}
        self.assertEqual(statuses["Engine Oil 1L"], "out")
        self.assertNotContains(resp, "123.45")  # never shows cost
        self.assertNotContains(resp, "Staff login")
        self.assertContains(resp, f'href="{reverse("accounts:login")}" class="shop-brand')  # the logo signs staff in
        self.assertEqual(self.client.get(reverse("accounts:login")).status_code, 200)

    def test_place_order_and_status_page(self):
        resp = self.client.post(reverse("shop:place_order"), {"cart": cart((self.pad, 2)), "name": "Juan", "phone": "0917"})
        order = CounterOrder.objects.get()
        self.assertRedirects(resp, reverse("shop:order", args=[order.token]) + "?new=1")
        self.assertEqual((order.status, order.number, order.item_count, order.total), ("PENDING", 1, 2, D("900.00")))
        self.assertEqual(order.items.get().unit_price, D("450.00"))
        page = self.client.get(reverse("shop:order", args=[order.token]))
        self.assertContains(page, "#001")
        self.assertContains(page, "show this number")
        self.pad.refresh_from_db()
        self.assertEqual(self.pad.quantity_on_hand, 5)  # nothing reserved or sold yet
        self.assertContains(self.client.get("/"), "is waiting at the counter")

    def test_order_rules(self):
        self.client.post(reverse("shop:place_order"), {"cart": cart((self.oil, 1))})
        self.client.post(reverse("shop:place_order"), {"cart": cart((self.pad, 6))})
        self.client.post(reverse("shop:place_order"), {"cart": "[]"})
        self.client.post(reverse("shop:place_order"), {"cart": cart((self.pad, 1)), "website": "spam"})
        self.assertFalse(CounterOrder.objects.exists())
        for _ in range(4):
            self.client.post(reverse("shop:place_order"), {"cart": cart((self.pad, 1))})
        self.assertEqual(CounterOrder.objects.count(), 3)  # at most 3 waiting per browser
        self.assertEqual(sorted(CounterOrder.objects.values_list("number", flat=True)), [1, 2, 3])

    def test_old_orders_expire(self):
        order = counter_orders.place_order(lines=[(self.pad.pk, 1)])
        CounterOrder.objects.filter(pk=order.pk).update(order_date=timezone.localdate() - datetime.timedelta(days=1))
        self.assertContains(self.client.get(reverse("shop:order", args=[order.token])), "expired")
        order.refresh_from_db()
        self.assertEqual(order.status, "EXPIRED")


class CounterOrderCashierTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.pad = stocked_product(qty=5, name="Brake Pad Front", price="450.00")
        self.order = counter_orders.place_order(lines=[(self.pad.pk, 2)], name="Juan", note="Front wheels")
        self.client.force_login(self.cashier)

    def checkout(self, **extra):
        data = {"cart": cart((self.pad, 2)), "payment_method": "CASH", "amount_tendered": "1000",
                "order_id": str(self.order.pk), **extra}
        return self.client.post(reverse("sales:checkout"), data)

    def test_counter_orders_page(self):
        resp = self.client.get(reverse("sales:counter_orders"))
        self.assertContains(resp, "#001")
        self.assertContains(resp, f"{reverse('sales:pos')}?order={self.order.pk}")
        self.assertEqual(resp.context["waiting_counter_orders"].count, 1)  # sidebar badge
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertEqual(self.client.get(reverse("sales:counter_orders")).status_code, 403)

    def test_pos_loads_order(self):
        resp = self.client.get(reverse("sales:pos"), {"order": self.order.pk})
        loaded = resp.context["pos_settings"]["order"]
        self.assertEqual(loaded["items"], [{"id": self.pad.pk, "qty": 2}])
        self.assertIn("Order #001 — Juan", loaded["label"])
        self.assertContains(resp, 'id="pos-order-field"')

    def test_checkout_marks_order_paid(self):
        resp = self.checkout()
        sale = Sale.objects.get()
        self.assertRedirects(resp, reverse("sales:receipt", args=[sale.pk]) + "?new=1", fetch_redirect_response=False)
        self.order.refresh_from_db()
        self.assertEqual((self.order.status, self.order.sale, self.order.handled_by), ("PAID", sale, self.cashier))
        self.client.logout()
        self.assertContains(self.client.get(reverse("shop:order", args=[self.order.token])), "Paid")
        # Charging the same order again is refused and sells nothing.
        self.client.force_login(self.cashier)
        self.checkout()
        self.assertEqual(Sale.objects.count(), 1)
        self.pad.refresh_from_db()
        self.assertEqual(self.pad.quantity_on_hand, 3)

    def test_failed_sale_keeps_order_waiting(self):
        self.checkout(amount_tendered="10")  # not enough cash
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "PENDING")
        self.assertFalse(Sale.objects.exists())

    def test_cancel_needs_reason(self):
        url = reverse("sales:counter_order_cancel", args=[self.order.pk])
        self.client.post(url, {"reason": ""})
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, "PENDING")
        self.client.post(url, {"reason": "Customer left"})
        self.order.refresh_from_db()
        self.assertEqual((self.order.status, self.order.cancel_reason), ("CANCELLED", "Customer left"))
        self.assertContains(self.client.get(reverse("shop:order", args=[self.order.token])), "Customer left")


class OrderSlipTests(TestCase):
    def setUp(self):
        self.pad = stocked_product(qty=5, name="Brake Pad Front", price="450.00")
        self.order = counter_orders.place_order(lines=[(self.pad.pk, 2)], name="Juan")

    def test_customer_can_print_slip_with_barcode(self):
        page = self.client.get(reverse("shop:order", args=[self.order.token]))
        self.assertContains(page, "Print order slip")
        self.assertContains(page, 'class="slip"')
        self.assertContains(page, reverse("shop:order_barcode", args=[self.order.token]), count=2)
        img = self.client.get(reverse("shop:order_barcode", args=[self.order.token]))
        self.assertEqual(img["Content-Type"], "image/png")
        self.assertTrue(img.content.startswith(b"\x89PNG"))
        self.assertEqual(self.client.get(reverse("shop:order_barcode", args=["wrong-token"])).status_code, 404)

    def test_paid_order_has_no_slip(self):
        CounterOrder.objects.filter(pk=self.order.pk).update(status="PAID")
        page = self.client.get(reverse("shop:order", args=[self.order.token]))
        self.assertNotContains(page, "Print order slip")
        self.assertNotContains(page, 'class="slip"')

    def test_scanning_slip_opens_order_in_pos(self):
        self.assertEqual(self.order.scan_code, f"ORD-{self.order.pk}")
        self.assertEqual(counter_orders.order_id_from_scan(f"ord-{self.order.pk} "), self.order.pk)
        self.assertIsNone(counter_orders.order_id_from_scan("BRK-001"))
        self.client.force_login(make_user(User.Roles.CASHIER))
        resp = self.client.get(reverse("sales:counter_orders"), {"q": self.order.scan_code})
        self.assertRedirects(resp, f"{reverse('sales:pos')}?order={self.order.pk}")
        pos = self.client.get(f"{reverse('sales:pos')}?order={self.order.pk}")
        self.assertEqual(pos.context["pos_settings"]["order"]["id"], self.order.pk)


class LiveStatusTests(TestCase):
    def setUp(self):
        self.pad = stocked_product(qty=5, name="Brake Pad Front", price="450.00")
        self.order = counter_orders.place_order(lines=[(self.pad.pk, 1)])
        self.cashier = make_user(User.Roles.CASHIER, first_name="Maria")
        self.status_url = reverse("shop:order_status", args=[self.order.token])

    def test_status_follows_the_counter(self):
        self.assertEqual(self.client.get(self.status_url).json(), {"status": "PENDING", "label": "Waiting at counter", "serving": ""})
        page = self.client.get(reverse("shop:order", args=[self.order.token]))
        self.assertContains(page, f'data-order-status="{self.status_url}"')
        self.assertContains(page, "shop_live.js")
        self.assertNotContains(page, 'http-equiv="refresh"')

        cashier = Client()
        cashier.force_login(self.cashier)
        cashier.get(reverse("sales:pos"), {"order": self.order.pk})  # Verify & charge
        state = self.client.get(self.status_url).json()
        self.assertTrue(state["serving"])
        self.assertContains(cashier.get(reverse("sales:counter_orders")), "Opened by")

        cashier.post(reverse("sales:checkout"), {"cart": cart((self.pad, 1)), "payment_method": "CASH",
                                                  "amount_tendered": "500", "order_id": str(self.order.pk)})
        state = self.client.get(self.status_url).json()
        self.assertEqual(state["status"], "PAID")
        self.assertEqual(state["receipt"], Sale.objects.get().receipt_number)
        self.assertEqual(self.client.get(reverse("shop:order_status", args=["nope"])).status_code, 404)

    def test_cashier_state_feed(self):
        self.client.force_login(self.cashier)
        feed = self.client.get(reverse("sales:counter_orders_state")).json()
        self.assertEqual(feed["waiting"], [[self.order.pk, ""]])
        self.assertEqual(feed["orders"], [{"id": self.order.pk, "code": "001", "name": "", "items": 1, "total": "450.00", "serving": ""}])
        page = self.client.get(reverse("sales:counter_orders"))
        self.assertEqual(page.context["live_state"], [[self.order.pk, ""]])
        self.assertIsNone(self.client.get(reverse("sales:counter_orders"), {"q": "juan"}).context["live_state"])
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertEqual(self.client.get(reverse("sales:counter_orders_state")).status_code, 403)

    def test_shop_notice_is_live(self):
        self.client.post(reverse("shop:place_order"), {"cart": cart((self.pad, 1))})
        page = self.client.get("/")
        self.assertContains(page, "data-order-status=")
        self.assertContains(page, "shop_live.js")


class CashierOrderAlertTests(TestCase):
    def test_alert_script_only_for_cashiers(self):
        self.client.force_login(make_user(User.Roles.CASHIER))
        page = self.client.get(reverse("dashboard:index"))
        self.assertContains(page, 'id="order-alert-root"')
        self.assertContains(page, "order_alerts.js")
        self.assertContains(page, 'id="counter-orders-badge"')
        for role in (User.Roles.INVENTORY, User.Roles.ACCOUNTING, User.Roles.OWNER):
            self.client.force_login(make_user(role))
            self.assertNotContains(self.client.get(reverse("dashboard:index")), "order_alerts.js", msg_prefix=role)


class QueueTests(TestCase):
    def setUp(self):
        self.pad = stocked_product(qty=20, name="Brake Pad Front", price="100.00")
        self.cashier = make_user(User.Roles.CASHIER, first_name="Maria")
        self.a = counter_orders.place_order(lines=[(self.pad.pk, 1)], name="Ana")
        self.b = counter_orders.place_order(lines=[(self.pad.pk, 2)], name="Ben")
        self.c = counter_orders.place_order(lines=[(self.pad.pk, 3)], name="Cy")

    def test_public_display_board(self):
        page = self.client.get(reverse("shop:queue_display"))
        self.assertContains(page, "queue_display.js")
        board = self.client.get(reverse("shop:queue_state")).json()
        self.assertEqual({k: board[k] for k in ("serving", "waiting", "done")},
                         {"serving": [], "waiting": ["001", "002", "003"], "done": []})

        self.client.force_login(self.cashier)
        self.client.post(reverse("sales:counter_order_call", args=[self.b.pk]))
        self.client.post(reverse("sales:checkout"), {"cart": cart((self.pad, 1)), "payment_method": "CASH",
                                                     "amount_tendered": "500", "order_id": str(self.a.pk)})
        self.client.post(reverse("sales:counter_order_cancel", args=[self.c.pk]), {"reason": "Left"})
        self.client.logout()
        board = self.client.get(reverse("shop:queue_state")).json()
        self.assertEqual([s["code"] for s in board["serving"]], ["002"])
        self.assertEqual(board["waiting"], [])
        self.assertEqual(board["done"], ["001"])
        self.assertNotIn("Ana", json.dumps(board))  # numbers only on the public board

    def test_call_again_re_announces(self):
        first = counter_orders.call(self.a.pk, self.cashier).serving_at
        again = counter_orders.call(self.a.pk, self.cashier).serving_at
        self.assertGreaterEqual(again, first)
        CounterOrder.objects.filter(pk=self.a.pk).update(status="PAID")
        with self.assertRaises(counter_orders.OrderError):
            counter_orders.call(self.a.pk, self.cashier)

    def test_staff_dashboard(self):
        counter_orders.call(self.a.pk, self.cashier)
        self.client.force_login(self.cashier)
        resp = self.client.get(reverse("sales:queue_dashboard"))
        stats = resp.context["stats"]
        self.assertEqual((stats["total"], len(stats["waiting"]), len(stats["serving"]), stats["paid_count"]), (3, 2, 1, 0))
        self.assertIsNotNone(stats["avg_wait"])
        self.assertEqual(sum(h["count"] for h in stats["hourly"]), 3)
        self.assertContains(resp, reverse("shop:queue_display"))
        self.assertContains(resp, reverse("sales:counter_order_call", args=[self.b.pk]))
        self.client.force_login(make_user(User.Roles.OWNER))
        owner = self.client.get(reverse("sales:queue_dashboard"))
        self.assertEqual(owner.status_code, 200)  # Owner (Sales history) sees it, read-only
        self.assertNotContains(owner, reverse("sales:counter_order_call", args=[self.b.pk]))
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertEqual(self.client.get(reverse("sales:queue_dashboard")).status_code, 403)
