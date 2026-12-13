import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.password_reset import submit_request
from apps.inventory.services import record_product_field_changes, snapshot_product_fields
from apps.inventory.tests.helpers import make_product, make_user
from apps.notifications import services as notify
from apps.sales.models import Customer, Sale
from apps.sales.services import SaleError, create_sale
from apps.sales.tests import next_ref, stocked_product

from .models import Notification


class OwnerFeedTests(TestCase):
    def setUp(self):
        self.admin = make_user(User.Roles.ADMIN)
        self.owner = make_user(User.Roles.OWNER)
        self.ceo = make_user(User.Roles.CEO)
        self.cashier = make_user(User.Roles.CASHIER, first_name="Ana", last_name="Cruz")

    def notes(self, user, **filters):
        return Notification.objects.filter(recipient=user, **filters)

    def test_owner_gets_existing_alerts_too(self):
        product = stocked_product(qty=5)
        self.assertTrue(self.notes(self.owner, category=Notification.Category.RECEIVED).exists())
        create_sale(cashier=self.cashier, lines=[(product.pk, 5)], payment_method="CARD", payment_reference=next_ref())
        self.assertTrue(self.notes(self.owner, title__startswith="Out of stock").exists())
        self.assertFalse(Notification.objects.filter(recipient__in=[self.ceo, self.cashier]).exists())

    def test_admin_only_chores_skip_the_owner(self):
        submit_request(self.cashier.username)
        self.assertTrue(self.notes(self.admin, title__startswith="Password reset").exists())
        self.assertFalse(self.notes(self.owner, title__startswith="Password reset").exists())

    def test_admin_only_links_are_dropped_for_owner(self):
        notify.user_changed(self.cashier, self.ceo, "updated")
        self.assertEqual(self.notes(self.owner).get().url, "")  # User pages are admin-only
        self.assertEqual(self.notes(self.admin).get().url, reverse("accounts:user_detail", args=[self.cashier.pk]))

    def test_each_sale_notifies_owner_but_not_the_cashier(self):
        product = stocked_product(qty=10, name="Brake Pad")
        Notification.objects.all().delete()
        sale = create_sale(cashier=self.cashier, lines=[(product.pk, 2)], payment_method="E_WALLET",
                           payment_reference="1012345678901")
        note = self.notes(self.owner, category=Notification.Category.SALE).get()
        self.assertEqual(note.title, f"Sale {sale.receipt_number}: ₱200.00")
        self.assertEqual(note.level, Notification.Level.SUCCESS)
        self.assertIn("Ana Cruz sold 2× Brake Pad", note.message)
        self.assertIn("ref 1012345678901", note.message)
        self.assertEqual(note.url, reverse("sales:receipt", args=[sale.pk]))
        self.assertTrue(self.notes(self.admin, category=Notification.Category.SALE).exists())
        self.assertFalse(self.notes(self.cashier).exists())

    def test_manual_discount_sale_is_a_warning(self):
        product = stocked_product(qty=10)
        Notification.objects.all().delete()
        create_sale(cashier=self.cashier, lines=[(product.pk, 1)], payment_method="CARD", payment_reference=next_ref(),
                    manual_discount={"type": "PERCENT", "value": "10", "reason": "Loyal buyer"})
        note = self.notes(self.owner, category=Notification.Category.SALE).get()
        self.assertEqual(note.level, Notification.Level.WARNING)
        self.assertIn("manual discount", note.title)
        self.assertIn("Loyal buyer", note.message)

    def test_failed_sale_sends_nothing(self):
        product = stocked_product(qty=1)
        Notification.objects.all().delete()
        with self.assertRaises(SaleError):
            create_sale(cashier=self.cashier, lines=[(product.pk, 2)], payment_method="CARD", payment_reference=next_ref())
        self.assertFalse(Notification.objects.exists())

    def test_label_price_mismatch_reaches_owner_via_checkout(self):
        product = stocked_product(qty=10, name="Oil Filter", price="150.00")
        Notification.objects.all().delete()
        self.client.force_login(self.cashier)
        cart = [{"id": product.pk, "qty": 1, "labelPrice": "120.00"}]
        self.client.post(reverse("sales:checkout"), {"cart": json.dumps(cart), "payment_method": "CASH",
                                                     "amount_tendered": "200"})
        sale = Sale.objects.get()
        self.assertEqual(sale.total, Decimal("150.00"))  # charged the current price
        note = self.notes(self.owner, category=Notification.Category.SALE).get()
        self.assertEqual(note.level, Notification.Level.WARNING)
        self.assertIn("label price mismatch", note.title)
        self.assertIn("Oil Filter label ₱120.00 vs now ₱150.00", note.message)

    def test_matching_or_bogus_label_price_is_not_a_mismatch(self):
        product = stocked_product(qty=10, price="150.00")
        Notification.objects.all().delete()
        self.client.force_login(self.cashier)
        for label in ("150.00", "abc", None):
            cart = [{"id": product.pk, "qty": 1, "labelPrice": label}]
            self.client.post(reverse("sales:checkout"), {"cart": json.dumps(cart), "payment_method": "CASH",
                                                         "amount_tendered": "200"})
        self.assertEqual(Sale.objects.count(), 3)
        self.assertFalse(self.notes(self.owner, title__contains="mismatch").exists())

    def test_price_change_notifies_owner(self):
        product = make_product(selling_price=Decimal("100.00"))
        manager = make_user(User.Roles.INVENTORY)
        before = snapshot_product_fields(product)
        product.selling_price = Decimal("120.00")
        product.save()
        record_product_field_changes(product, before, manager)
        note = self.notes(self.owner, category=Notification.Category.PRICE).get()
        self.assertEqual(note.level, Notification.Level.WARNING)
        self.assertIn("Selling price ₱100.00 → ₱120.00", note.message)
        self.assertIn("reprint", note.message)

    def test_new_customer_notifies_owner(self):
        self.client.force_login(self.cashier)
        self.client.post(reverse("sales:customer_create"), {"name": "Maria Santos", "phone": "09171234567"})
        customer = Customer.objects.get()
        note = self.notes(self.owner, category=Notification.Category.CUSTOMER).get()
        self.assertEqual(note.title, "New customer: Maria Santos")
        self.assertEqual(note.url, reverse("sales:customer_log", args=[customer.pk]))


class OwnerNotificationPagesTests(TestCase):
    def test_owner_has_bell_sidebar_link_and_pages(self):
        owner = make_user(User.Roles.OWNER)
        note = Notification.objects.create(recipient=owner, category=Notification.Category.SALE, title="Sale X",
                                           url=reverse("sales:sale_list"))
        self.client.force_login(owner)
        page = self.client.get(reverse("dashboard:index"))
        self.assertContains(page, "bi-bell")
        self.assertContains(page, reverse("notifications:list"))
        self.assertNotContains(page, "Password Requests")
        self.assertEqual(self.client.get(reverse("notifications:list")).status_code, 200)
        self.assertRedirects(self.client.get(reverse("notifications:open", args=[note.pk])),
                             reverse("sales:sale_list"), fetch_redirect_response=False)
        note.refresh_from_db()
        self.assertTrue(note.is_read)
