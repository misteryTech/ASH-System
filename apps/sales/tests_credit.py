import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import RolePermission, User
from apps.inventory.tests.helpers import make_user
from apps.notifications.models import Notification

from .models import CreditPayment, Customer, Sale
from .services import SaleError, create_sale, record_credit_payment
from .tests import stocked_product


def credit_customer(limit="1000", balance="0", **extra):
    fields = {"name": "Pedro Reyes", "id_type": "DRIVERS", "id_number": "N01-23-456789",
              "credit_limit": Decimal(limit), "credit_balance": Decimal(balance), **extra}
    return Customer.objects.create(**fields)


class CreditSaleTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.owner = make_user(User.Roles.OWNER)
        self.product = stocked_product(qty=50, price="100.00")

    def sell(self, customer, qty=1, **extra):
        return create_sale(cashier=self.cashier, lines=[(self.product.pk, qty)], payment_method="CREDIT",
                           customer_id=customer.pk if customer else None, **extra)

    def test_credit_sale_adds_to_balance(self):
        customer = credit_customer(limit="1000", balance="200")
        sale = self.sell(customer, qty=3)
        customer.refresh_from_db()
        self.assertEqual(customer.credit_balance, Decimal("500.00"))
        self.assertEqual(sale.credit_balance_after, Decimal("500.00"))
        self.assertEqual((sale.amount_tendered, sale.change_due, sale.payment_reference), (Decimal("300.00"), 0, None))
        note = Notification.objects.get(recipient=self.owner, category="SALE")
        self.assertIn("(on credit)", note.title)
        self.assertIn("now owes ₱500.00", note.message)

    def test_over_the_limit_is_refused_and_nothing_changes(self):
        customer = credit_customer(limit="1000", balance="900")
        with self.assertRaisesMessage(SaleError, "only ₱100.00 credit left"):
            self.sell(customer, qty=2)
        customer.refresh_from_db()
        self.assertEqual(customer.credit_balance, Decimal("900.00"))
        self.assertFalse(Sale.objects.exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity_on_hand, 50)
        self.sell(customer, qty=1)  # exactly the room left is fine
        customer.refresh_from_db()
        self.assertEqual(customer.credit_balance, Decimal("1000.00"))

    def test_who_cannot_buy_on_credit(self):
        cases = [
            (None, "Pick the customer"),
            (credit_customer(name="No Limit", limit="0", id_number="A1"), "no store credit"),
            (credit_customer(name="No ID", id_type="", id_number=""), "no ID on file"),
        ]
        for customer, message in cases:
            with self.subTest(message):
                with self.assertRaisesMessage(SaleError, message):
                    self.sell(customer)
        inactive = credit_customer(name="Gone", id_number="B2", is_active=False)
        with self.assertRaisesMessage(SaleError, "not found"):
            self.sell(inactive)

    def test_vip_discount_still_applies_on_credit(self):
        customer = credit_customer(is_vip=True, discount_percent=Decimal("10"))
        sale = self.sell(customer, qty=2)
        self.assertEqual(sale.total, Decimal("180.00"))
        customer.refresh_from_db()
        self.assertEqual(customer.credit_balance, Decimal("180.00"))


class CreditPaymentTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.owner = make_user(User.Roles.OWNER)

    def test_payment_reduces_balance_and_notifies(self):
        customer = credit_customer(balance="500")
        payment = record_credit_payment(customer=customer, amount="200", method="CASH", user=self.cashier)
        customer.refresh_from_db()
        self.assertEqual(customer.credit_balance, Decimal("300.00"))
        self.assertEqual(payment.balance_after, Decimal("300.00"))
        self.assertTrue(Notification.objects.filter(recipient=self.owner, title__startswith="Credit payment").exists())

    def test_overpaying_and_bad_amounts_are_refused(self):
        customer = credit_customer(balance="100")
        for amount, message in (("150", "owes only ₱100.00"), ("0", "more than ₱0.00"), ("abc", "Enter the amount")):
            with self.subTest(amount):
                with self.assertRaisesMessage(SaleError, message):
                    record_credit_payment(customer=customer, amount=amount, method="CASH", user=self.cashier)
        with self.assertRaisesMessage(SaleError, "GCash / Maya reference number"):
            record_credit_payment(customer=customer, amount="50", method="E_WALLET", user=self.cashier)
        self.assertFalse(CreditPayment.objects.exists())

    def test_payment_page_and_permission(self):
        customer = credit_customer(balance="300")
        url = reverse("sales:credit_payment", args=[customer.pk])
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertEqual(self.client.post(url, {"amount": "10", "method": "CASH"}).status_code, 403)
        self.client.force_login(self.cashier)
        resp = self.client.post(url, {"amount": "300", "method": "E_WALLET", "reference": "1012 3456"})
        self.assertRedirects(resp, reverse("sales:customer_edit", args=[customer.pk]), fetch_redirect_response=False)
        customer.refresh_from_db()
        self.assertEqual(customer.credit_balance, 0)
        self.assertEqual(CreditPayment.objects.get().reference, "10123456")

    def test_store_credit_page(self):
        credit_customer(name="Owes Money", balance="250")
        credit_customer(name="Paid Up", id_number="X9")
        Customer.objects.create(name="No Credit")
        self.client.force_login(make_user(User.Roles.ACCOUNTING))
        resp = self.client.get(reverse("sales:credit_list"))
        self.assertContains(resp, "Owes Money")
        self.assertContains(resp, "Paid Up")
        self.assertNotContains(resp, "No Credit")
        self.assertEqual(resp.context["totals"]["owed"], Decimal("250.00"))
        owing = self.client.get(reverse("sales:credit_list"), {"owing": "1"})
        self.assertNotContains(owing, "Paid Up")


class CustomerCreditFormTests(TestCase):
    def test_cashier_can_record_id_but_not_set_limit(self):
        self.client.force_login(make_user(User.Roles.CASHIER))
        resp = self.client.get(reverse("sales:customer_create"))
        self.assertContains(resp, 'name="id_type"')
        self.assertNotContains(resp, 'name="credit_limit"')
        self.client.post(reverse("sales:customer_create"), {
            "name": "Ana", "id_type": "PHILSYS", "id_number": " 1234 5678 9012 ", "credit_limit": "5000",
            "is_active": "on",
        })
        customer = Customer.objects.get()
        self.assertEqual((customer.id_number, customer.credit_limit), ("1234 5678 9012", 0))

    def test_admin_sets_limit_only_with_id(self):
        admin = make_user(User.Roles.ADMIN)
        owner = make_user(User.Roles.OWNER)
        self.client.force_login(admin)
        resp = self.client.post(reverse("sales:customer_create"), {"name": "Ben", "credit_limit": "5000", "is_active": "on", "discount_percent": "0"})
        self.assertContains(resp, "Store credit needs the customer")
        self.assertFalse(Customer.objects.exists())
        self.client.post(reverse("sales:customer_create"), {
            "name": "Ben", "id_type": "PASSPORT", "id_number": "p123", "credit_limit": "5000", "is_active": "on",
            "discount_percent": "0",
        })
        customer = Customer.objects.get()
        self.assertEqual((customer.credit_limit, customer.id_number), (Decimal("5000.00"), "P123"))
        self.assertTrue(customer.can_buy_on_credit)
        self.assertTrue(Notification.objects.filter(recipient=owner, title__startswith="Credit limit set").exists())

    def test_same_id_twice_is_refused(self):
        credit_customer(id_type="PASSPORT", id_number="P123")
        self.client.force_login(make_user(User.Roles.CASHIER))
        resp = self.client.post(reverse("sales:customer_create"), {
            "name": "Copy", "id_type": "PASSPORT", "id_number": "p123", "is_active": "on",
        })
        self.assertContains(resp, "already registered with this ID")

    def test_credit_limit_permission_can_be_granted(self):
        RolePermission.objects.create(role=User.Roles.CASHIER, permission=RolePermission.Permission.CUSTOMERS_CREDIT)
        self.client.force_login(make_user(User.Roles.CASHIER))
        self.assertContains(self.client.get(reverse("sales:customer_create")), 'name="credit_limit"')


class PosCreditTests(TestCase):
    def test_pos_offers_credit_and_customer_credit_data(self):
        credit_customer(limit="1000", balance="250")
        self.client.force_login(make_user(User.Roles.CASHIER))
        resp = self.client.get(reverse("sales:pos"))
        self.assertContains(resp, 'id="pay-CREDIT"')
        self.assertContains(resp, 'id="pos-credit-box"')
        data = resp.context["customers_data"][0]
        self.assertEqual((data["credit"], data["creditAvailable"]), (True, "750.00"))

    def test_checkout_on_credit_and_receipt(self):
        customer = credit_customer(limit="1000")
        product = stocked_product(qty=5, price="100.00")
        cashier = make_user(User.Roles.CASHIER)
        self.client.force_login(cashier)
        self.client.post(reverse("sales:checkout"), {
            "cart": json.dumps([{"id": product.pk, "qty": 2}]), "payment_method": "CREDIT", "customer_id": customer.pk,
        })
        sale = Sale.objects.get()
        receipt = self.client.get(reverse("sales:receipt", args=[sale.pk]))
        self.assertContains(receipt, "Charged to account")
        self.assertContains(receipt, "Customer signature")
        self.assertContains(receipt, "₱200.00")
