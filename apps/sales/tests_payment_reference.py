import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.tests.helpers import make_user

from .models import Sale
from .services import SaleError, create_sale
from .tests import stocked_product


class PaymentReferenceServiceTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.product = stocked_product(qty=20)

    def sell(self, method, reference=None, **extra):
        return create_sale(cashier=self.cashier, lines=[(self.product.pk, 1)], payment_method=method,
                           payment_reference=reference, **extra)

    def test_gcash_and_card_need_a_transaction_number(self):
        for method, message in (("E_WALLET", "GCash / Maya reference number"),
                                ("CARD", "card transaction / approval number")):
            for blank in (None, "", "   "):
                with self.subTest(method=method, reference=blank):
                    with self.assertRaisesMessage(SaleError, message):
                        self.sell(method, blank)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity_on_hand, 20)
        self.assertFalse(Sale.objects.exists())

    def test_bad_characters_or_too_short_are_refused(self):
        for bad in ("12", "REF#123", "ref/0001", "x" * 65):
            with self.subTest(bad):
                with self.assertRaises(SaleError):
                    self.sell("E_WALLET", bad)

    def test_reference_is_normalised_and_stored(self):
        sale = self.sell("E_WALLET", " 1012 345 678901 ")
        self.assertEqual(sale.payment_reference, "1012345678901")
        card = self.sell("CARD", "ab-12cd")
        self.assertEqual(card.payment_reference, "AB-12CD")

    def test_cash_ignores_any_reference(self):
        sale = self.sell("CASH", "1012345678901", amount_tendered=Decimal("100"))
        self.assertIsNone(sale.payment_reference)
        self.sell("CASH", None, amount_tendered=Decimal("100"))  # two cash sales, no clash on NULL

    def test_same_number_twice_is_refused_with_the_first_receipt(self):
        first = self.sell("E_WALLET", "1012345678901")
        with self.assertRaisesMessage(SaleError, first.receipt_number):
            self.sell("E_WALLET", "1012 3456 78901")
        self.assertEqual(Sale.objects.count(), 1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity_on_hand, 19)

    def test_same_number_on_a_different_method_is_allowed(self):
        self.sell("E_WALLET", "123456")
        self.assertEqual(self.sell("CARD", "123456").payment_reference, "123456")


class PaymentReferenceViewTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.product = stocked_product(qty=5, name="Spark Plug")
        self.client.force_login(self.cashier)

    def checkout(self, **data):
        payload = {"cart": json.dumps([{"id": self.product.pk, "qty": 1}]), **data}
        return self.client.post(reverse("sales:checkout"), payload)

    def test_pos_page_has_reference_field(self):
        resp = self.client.get(reverse("sales:pos"))
        self.assertContains(resp, 'name="payment_reference"')

    def test_gcash_checkout_shows_reference_on_receipt_and_history(self):
        resp = self.checkout(payment_method="E_WALLET", payment_reference="1012 345 678901")
        sale = Sale.objects.get()
        self.assertRedirects(resp, reverse("sales:receipt", args=[sale.pk]) + "?new=1")
        self.assertEqual(sale.payment_reference, "1012345678901")
        receipt = self.client.get(reverse("sales:receipt", args=[sale.pk]))
        self.assertContains(receipt, "Ref. No.")
        self.assertContains(receipt, "1012345678901")

        found = self.client.get(reverse("sales:sale_list"), {"q": "1012 345"})
        self.assertEqual(list(found.context["page_obj"]), [sale])
        self.assertContains(found, "1012345678901")

    def test_card_receipt_label(self):
        self.checkout(payment_method="CARD", payment_reference="APR123")
        receipt = self.client.get(reverse("sales:receipt", args=[Sale.objects.get().pk]))
        self.assertContains(receipt, "Card Txn No.")

    def test_missing_reference_returns_to_pos(self):
        resp = self.checkout(payment_method="CARD")
        self.assertRedirects(resp, reverse("sales:pos"), fetch_redirect_response=False)
        self.assertContains(self.client.get(reverse("sales:pos")), "card transaction / approval number")
        self.assertFalse(Sale.objects.exists())

    def test_cash_receipt_has_no_reference_line(self):
        self.checkout(payment_method="CASH", amount_tendered="500", payment_reference="999999")
        sale = Sale.objects.get()
        self.assertIsNone(sale.payment_reference)
        self.assertNotContains(self.client.get(reverse("sales:receipt", args=[sale.pk])), "Ref. No.")
