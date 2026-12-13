import datetime
from decimal import Decimal

from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.stock_fifo import MovementType, consume_stock_fifo, receive_stock
from apps.inventory.tests.helpers import make_product, make_user

from .models import Notification
from .services import check_expiring_batches

TODAY = datetime.date.today()


def titles(user):
    return list(user.notifications.order_by("id").values_list("title", flat=True))


@override_settings(LOW_MARGIN_PERCENT=10)
class InventoryNotificationTests(TestCase):
    def setUp(self):
        self.admin = make_user(User.Roles.ADMIN)
        self.other_admin = make_user(User.Roles.ADMIN)
        self.clerk = make_user(User.Roles.INVENTORY)
        self.product = make_product(name="Brake Pad", reorder_level=3)  # selling ₱99

    def receive(self, qty, cost, user=None, **extra):
        return receive_stock(
            product=self.product, quantity=qty, unit_cost=Decimal(cost),
            date_received=TODAY, user=user or self.clerk, **extra,
        )

    def test_stock_received_goes_to_admins_only(self):
        batch = self.receive(5, "10.00")
        for admin in (self.admin, self.other_admin):
            n = admin.notifications.get(category=Notification.Category.RECEIVED)
            self.assertEqual(n.title, "Stock received: Brake Pad")
            self.assertIn(batch.batch_number, n.message)
            self.assertEqual(n.url, reverse("inventory:stock_batch_detail", args=[batch.pk]))
        self.assertFalse(self.clerk.notifications.exists())

    def test_admin_is_not_notified_about_their_own_receipt(self):
        self.receive(5, "10.00", user=self.admin)
        self.assertFalse(self.admin.notifications.filter(category=Notification.Category.RECEIVED).exists())
        self.assertTrue(self.other_admin.notifications.filter(category=Notification.Category.RECEIVED).exists())

    def test_cost_up_and_low_margin_alerts(self):
        self.receive(5, "10.00")
        self.assertFalse(self.admin.notifications.filter(category=Notification.Category.COST).exists())
        self.receive(5, "12.00")  # ▲ higher
        self.assertIn("Cost went up: Brake Pad", titles(self.admin))
        self.receive(1, "95.00")  # ▲ higher and only 4% margin
        low = self.admin.notifications.get(title="Low margin: Brake Pad")
        self.assertEqual(low.level, Notification.Level.WARNING)
        self.assertIn("4.0%", low.message)

    def test_low_stock_then_out_of_stock(self):
        self.receive(5, "10.00")
        consume_stock_fifo(self.product, 1, MovementType.SALE, user=self.clerk)  # 4 left, above reorder 3
        self.assertFalse(self.admin.notifications.filter(category=Notification.Category.STOCK).exists())
        consume_stock_fifo(self.product, 2, MovementType.SALE, user=self.clerk)  # 2 left → low
        self.assertIn("Low stock: Brake Pad", titles(self.admin))
        consume_stock_fifo(self.product, 2, MovementType.SALE, user=self.clerk)  # 0 left → out
        out = self.admin.notifications.get(title="Out of stock: Brake Pad")
        self.assertEqual(out.level, Notification.Level.DANGER)

    def test_expiring_and_expired_batches_alert_once(self):
        soon = self.receive(2, "10.00", expiry_date=TODAY + datetime.timedelta(days=10))
        self.assertIn("Expiring soon: Brake Pad", titles(self.admin))
        check_expiring_batches()
        check_expiring_batches()
        self.assertEqual(self.admin.notifications.filter(title__startswith="Expiring soon").count(), 1)

        # Eleven days later the same batch has expired → one "Expired" alert.
        check_expiring_batches(today=TODAY + datetime.timedelta(days=11))
        check_expiring_batches(today=TODAY + datetime.timedelta(days=11))
        expired = self.admin.notifications.filter(title__startswith="Expired stock")
        self.assertEqual(expired.count(), 1)
        self.assertIn(soon.batch_number, expired.get().message)

    def test_far_expiry_does_not_alert(self):
        self.receive(2, "10.00", expiry_date=TODAY + datetime.timedelta(days=90))
        self.assertFalse(self.admin.notifications.filter(title__startswith="Expir").exists())

    def test_failed_receipt_sends_nothing(self):
        with self.assertRaises(Exception):
            self.receive(1, "200.00")  # no margin → refused
        self.assertFalse(Notification.objects.exists())


class ChangeNotificationTests(TestCase):
    def setUp(self):
        self.admin = make_user(User.Roles.ADMIN)
        self.watcher = make_user(User.Roles.ADMIN)
        self.client.force_login(self.admin)

    def test_user_created_edited_deactivated_reactivated(self):
        self.client.post(reverse("accounts:user_create"), {
            "first_name": "Ana", "last_name": "Cruz", "username": "ana", "email": "ana@example.com",
            "role": User.Roles.CASHIER, "password1": "Str0ng-pass-123", "password2": "Str0ng-pass-123",
        })
        ana = User.objects.get(username="ana")
        self.client.post(reverse("accounts:user_toggle_status", args=[ana.pk]))
        self.client.post(reverse("accounts:user_toggle_status", args=[ana.pk]))
        self.assertEqual(
            titles(self.watcher),
            ["User created: ana", "User deactivated: ana", "User reactivated: ana"],
        )
        self.assertFalse(self.admin.notifications.exists())  # not told about own actions

    def test_product_created_and_deactivated(self):
        clerk = make_user(User.Roles.INVENTORY)
        product = make_product(name="Oil Filter")
        from apps.inventory.services import record_product_field_changes, snapshot_product_fields
        from apps.notifications.services import product_created

        product_created(product, clerk)
        before = snapshot_product_fields(product)
        product.is_active = False
        product.save()
        record_product_field_changes(product, before, clerk)
        self.assertEqual(titles(self.admin), ["Product created: Oil Filter", "Product deactivated: Oil Filter"])


class NotificationUiTests(TestCase):
    def setUp(self):
        self.admin = make_user(User.Roles.ADMIN)
        product = make_product()
        self.n1 = Notification.objects.create(
            recipient=self.admin, category="STOCK", title="Low stock: Belt",
            url=reverse("inventory:product_detail", args=[product.pk]),
        )
        self.n2 = Notification.objects.create(recipient=self.admin, category="USER", title="User created: x")

    def test_bell_shows_unread_count_for_admin(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("dashboard:index"))
        self.assertEqual(resp.context["notif_unread_count"], 2)
        self.assertContains(resp, "You have 2 new notifications")
        self.assertContains(resp, "Low stock: Belt")

    def test_no_bell_for_other_roles(self):
        # Inventory In-Charges have the bell for stock alerts (inventory/tests/test_low_stock.py);
        # Accounting has it for credit limit requests (sales/tests_credit_requests.py).
        for role in (User.Roles.CEO, User.Roles.CASHIER):
            with self.subTest(role=role):
                self.client.force_login(make_user(role))
                resp = self.client.get(reverse("dashboard:index"))
                self.assertNotContains(resp, "bi-bell")
                self.assertEqual(self.client.get(reverse("notifications:list")).status_code, 403)

    def test_open_marks_read_and_redirects(self):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("notifications:open", args=[self.n1.pk]))
        self.assertRedirects(resp, self.n1.url)
        self.n1.refresh_from_db()
        self.assertTrue(self.n1.is_read)
        self.assertIsNotNone(self.n1.read_at)

    def test_cannot_open_someone_elses_notification(self):
        self.client.force_login(make_user(User.Roles.ADMIN))
        self.assertEqual(self.client.get(reverse("notifications:open", args=[self.n1.pk])).status_code, 404)

    def test_mark_all_read_and_list_filters(self):
        self.client.force_login(self.admin)
        # Check the page's own list (the header bell on every page also lists recent items).
        resp = self.client.get(reverse("notifications:list"), {"category": "USER"})
        self.assertEqual([n.title for n in resp.context["page_obj"]], ["User created: x"])
        self.client.post(reverse("notifications:mark_all_read"))
        self.assertFalse(self.admin.notifications.filter(is_read=False).exists())
        resp = self.client.get(reverse("notifications:list"), {"status": "unread"})
        self.assertEqual(list(resp.context["page_obj"]), [])
        self.assertContains(resp, "No new notifications")
