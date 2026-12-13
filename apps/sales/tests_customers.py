import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import RolePermission, User
from apps.inventory.tests.helpers import make_user
from apps.notifications.models import Notification
from apps.store.models import StoreSettings

from .models import Customer, Sale
from .services import SaleError, create_sale, percent_of
from .tests import next_ref, stocked_product

PERCENT = lambda value, reason="Loyal customer": {"type": "PERCENT", "value": value, "reason": reason}  # noqa: E731
AMOUNT = lambda value, reason="Bulk order": {"type": "AMOUNT", "value": value, "reason": reason}  # noqa: E731


def make_customer(name="Juan Dela Cruz", vip=False, percent="0", **extra):
    return Customer.objects.create(name=name, is_vip=vip, discount_percent=Decimal(percent), **extra)


class DiscountServiceTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.product = stocked_product(qty=50, cost="40.00", price="100.00")

    def sell(self, qty=3, **kwargs):
        kwargs.setdefault("payment_method", "CARD")
        if kwargs["payment_method"] != "CASH":
            kwargs.setdefault("payment_reference", next_ref())
        return create_sale(cashier=self.cashier, lines=[(self.product.pk, qty)], **kwargs)

    def test_vip_discount_applies_automatically(self):
        vip = make_customer(vip=True, percent="10")
        sale = self.sell(customer_id=vip.pk)
        self.assertEqual((sale.subtotal, sale.discount_amount, sale.total), (Decimal("300.00"), Decimal("30.00"), Decimal("270.00")))
        self.assertEqual((sale.discount_type, sale.discount_percent), (Sale.DiscountType.VIP, Decimal("10.00")))
        self.assertEqual((sale.customer, sale.customer_name), (vip, "Juan Dela Cruz"))
        self.assertEqual(sale.discount_label, "VIP discount (10%)")
        self.assertEqual(sale.gross_profit, Decimal("150.00"))  # 270 - 3 × 40

    def test_regular_customer_or_vip_switched_off_gets_no_discount(self):
        regular = make_customer()
        former_vip = make_customer("Ana", vip=False, percent="15")  # % kept but not VIP
        for customer in (regular, former_vip):
            sale = self.sell(customer_id=customer.pk)
            self.assertEqual((sale.discount_type, sale.total), (Sale.DiscountType.NONE, Decimal("300.00")))

    def test_manual_percent_and_amount(self):
        sale = self.sell(manual_discount=PERCENT("15"))
        self.assertEqual((sale.discount_amount, sale.total, sale.discount_reason), (Decimal("45.00"), Decimal("255.00"), "Loyal customer"))
        self.assertEqual(sale.discount_label, "Discount (15%)")
        sale = self.sell(manual_discount=AMOUNT("50"))
        self.assertEqual((sale.discount_amount, sale.total, sale.discount_percent), (Decimal("50.00"), Decimal("250.00"), None))

    def test_manual_discount_replaces_vip(self):
        vip = make_customer(vip=True, percent="10")
        sale = self.sell(customer_id=vip.pk, manual_discount=PERCENT("5"))
        self.assertEqual((sale.discount_type, sale.discount_amount), (Sale.DiscountType.MANUAL, Decimal("15.00")))

    def test_cashier_is_capped_but_administrator_is_not(self):
        with self.assertRaisesMessage(SaleError, "The most you can give is 20%"):
            self.sell(manual_discount=PERCENT("25"))
        with self.assertRaisesMessage(SaleError, "The most you can give is 20%"):
            self.sell(manual_discount=AMOUNT("61"))  # 20.33% of 300
        settings_obj = StoreSettings.load()
        settings_obj.max_manual_discount_percent = Decimal("30")
        settings_obj.save()
        self.assertEqual(self.sell(manual_discount=PERCENT("25")).total, Decimal("225.00"))

        admin = make_user(User.Roles.ADMIN)
        sale = create_sale(cashier=admin, lines=[(self.product.pk, 1)], payment_method="CARD", payment_reference=next_ref(),
                           manual_discount=PERCENT("50", "Owner approved"))
        self.assertEqual(sale.total, Decimal("50.00"))

    def test_invalid_manual_discounts(self):
        cases = [
            (PERCENT("10", reason="  "), "reason"),
            (PERCENT("0"), "more than zero"),
            (PERCENT("abc"), "valid discount"),
            (PERCENT("101"), "more than 100%"),
            (AMOUNT("301"), "more than the subtotal"),
            ({"type": "BOGUS", "value": "5", "reason": "x"}, "percent or amount"),
        ]
        for manual, message in cases:
            with self.subTest(message), self.assertRaisesMessage(SaleError, message):
                self.sell(manual_discount=manual)
        self.assertFalse(Sale.objects.exists())

    def test_discount_needs_permission(self):
        clerk = make_user(User.Roles.INVENTORY)
        RolePermission.objects.create(role=User.Roles.INVENTORY, permission=RolePermission.Permission.POS_SELL)
        with self.assertRaisesMessage(SaleError, "not allowed to give discounts"):
            create_sale(cashier=clerk, lines=[(self.product.pk, 1)], payment_method="CARD", payment_reference=next_ref(), manual_discount=PERCENT("5"))
        vip = make_customer(vip=True, percent="10")  # VIP discount needs no permission
        sale = create_sale(cashier=clerk, lines=[(self.product.pk, 1)], payment_method="CARD", payment_reference=next_ref(), customer_id=vip.pk)
        self.assertEqual(sale.total, Decimal("90.00"))

    def test_discount_cannot_go_below_minimum_selling_price(self):
        self.product.minimum_selling_price = Decimal("95.00")
        self.product.save()
        vip = make_customer(vip=True, percent="10")
        with self.assertRaisesMessage(SaleError, "below the minimum selling prices"):
            self.sell(customer_id=vip.pk)
        self.assertEqual(self.sell(manual_discount=PERCENT("5")).total, Decimal("285.00"))  # exactly at the floor

    def test_inactive_or_missing_customer_is_refused(self):
        gone = make_customer(is_active=False)
        for customer_id in (gone.pk, 999999, "abc"):
            with self.assertRaisesMessage(SaleError, "customer was not found"):
                self.sell(customer_id=customer_id)

    def test_cash_must_cover_discounted_total(self):
        vip = make_customer(vip=True, percent="10")
        sale = self.sell(customer_id=vip.pk, payment_method="CASH", amount_tendered=Decimal("270"))
        self.assertEqual(sale.change_due, Decimal("0.00"))

    def test_rounding_is_half_up(self):
        self.assertEqual(percent_of(Decimal("99.99"), Decimal("12.5")), Decimal("12.50"))  # 12.49875
        self.assertEqual(percent_of(Decimal("0.10"), Decimal("5")), Decimal("0.01"))  # 0.005 rounds up


class CustomerPagesTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.admin = make_user(User.Roles.ADMIN)
        self.other_admin = make_user(User.Roles.ADMIN)

    def test_access(self):
        for role in (User.Roles.OWNER, User.Roles.CEO, User.Roles.INVENTORY, User.Roles.ACCOUNTING):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(reverse("sales:customer_list")).status_code, 403, role)
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.get(reverse("sales:customer_list")).status_code, 200)

    def test_cashier_registers_customer_but_cannot_make_vip(self):
        self.client.force_login(self.cashier)
        page = self.client.get(reverse("sales:customer_create"))
        self.assertNotContains(page, 'name="is_vip"')
        self.assertContains(page, "VIP discounts and credit limits are set by an authorised user")
        self.client.post(reverse("sales:customer_create"), {
            "name": "  Maria   Santos ", "phone": "09171234567", "is_active": "on",
            "is_vip": "on", "discount_percent": "50",  # ignored: not on the form for a cashier
        })
        customer = Customer.objects.get()
        self.assertEqual((customer.name, customer.is_vip, customer.discount_percent), ("Maria Santos", False, Decimal("0")))
        self.assertEqual(customer.created_by, self.cashier)

    def test_admin_sets_vip_and_other_admins_are_told(self):
        customer = make_customer()
        self.client.force_login(self.admin)
        resp = self.client.post(reverse("sales:customer_edit", args=[customer.pk]), {
            "name": customer.name, "is_active": "on", "is_vip": "on", "discount_percent": "12.5",
        })
        self.assertRedirects(resp, reverse("sales:customer_edit", args=[customer.pk]))
        customer.refresh_from_db()
        self.assertEqual((customer.is_vip, customer.discount_percent), (True, Decimal("12.50")))
        note = Notification.objects.get(recipient=self.other_admin)
        self.assertIn("12.5% off", note.message)

    def test_vip_needs_a_discount_and_phone_must_be_unique(self):
        make_customer("Ana", phone="0917")
        self.client.force_login(self.admin)
        resp = self.client.post(reverse("sales:customer_create"), {
            "name": "Ben", "phone": "0917", "is_active": "on", "is_vip": "on", "discount_percent": "0",
        })
        self.assertContains(resp, "Another customer already has this phone number.")
        self.assertContains(resp, "Set the VIP discount")
        self.assertEqual(Customer.objects.count(), 1)

    def test_register_from_pos_returns_with_customer_selected(self):
        self.client.force_login(self.cashier)
        resp = self.client.post(reverse("sales:customer_create") + "?next=pos", {"name": "Walk-in Regular", "is_active": "on"})
        customer = Customer.objects.get()
        self.assertRedirects(resp, f"{reverse('sales:pos')}?customer={customer.pk}", fetch_redirect_response=False)
        pos = self.client.get(f"{reverse('sales:pos')}?customer={customer.pk}")
        self.assertEqual(pos.context["pos_settings"]["preselectCustomer"], str(customer.pk))

    def test_customer_page_shows_purchase_history(self):
        product = stocked_product()
        vip = make_customer(vip=True, percent="10")
        create_sale(cashier=self.cashier, lines=[(product.pk, 2)], payment_method="CARD", payment_reference=next_ref(), customer_id=vip.pk)
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("sales:customer_edit", args=[vip.pk]))
        self.assertEqual(resp.context["history"]["count"], 1)
        self.assertEqual(resp.context["history"]["spent"], Decimal("180.00"))
        self.assertEqual(resp.context["history"]["saved"], Decimal("20.00"))


class PosDiscountViewTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.product = stocked_product(qty=10)
        self.vip = make_customer(vip=True, percent="10")
        make_customer("Old", is_active=False)

    def test_pos_page_has_customers_and_discount_button(self):
        self.client.force_login(self.cashier)
        resp = self.client.get(reverse("sales:pos"))
        self.assertEqual([c["name"] for c in resp.context["customers_data"]], ["Juan Dela Cruz"])
        self.assertEqual(resp.context["customers_data"][0]["discount"], "10.00")
        self.assertEqual(resp.context["pos_settings"]["discountCap"], "20.00")
        self.assertContains(resp, 'id="discountModal"')
        self.assertContains(resp, "You can give up to 20% off.")

    def test_no_discount_button_without_permission(self):
        RolePermission.objects.filter(role=User.Roles.CASHIER, permission="pos_discount").delete()
        self.client.force_login(self.cashier)
        resp = self.client.get(reverse("sales:pos"))
        self.assertNotContains(resp, 'id="discountModal"')
        self.assertFalse(resp.context["pos_settings"]["canDiscount"])

    def test_checkout_with_customer_and_manual_discount_then_receipt(self):
        self.client.force_login(self.cashier)
        self.client.post(reverse("sales:checkout"), {
            "cart": json.dumps([{"id": self.product.pk, "qty": 2}]), "payment_method": "CASH",
            "amount_tendered": "500", "customer_id": str(self.vip.pk),
            "discount_type": "AMOUNT", "discount_value": "20", "discount_reason": "Scratched packaging",
        })
        sale = Sale.objects.get()
        self.assertEqual((sale.subtotal, sale.discount_amount, sale.total, sale.change_due),
                         (Decimal("200.00"), Decimal("20.00"), Decimal("180.00"), Decimal("320.00")))
        receipt = self.client.get(reverse("sales:receipt", args=[sale.pk]))
        for text in ("Juan Dela Cruz", "Subtotal", "−₱20.00", "Reason: Scratched packaging", "₱180.00"):
            self.assertContains(receipt, text)

    def test_sales_history_shows_discount_and_filters_by_customer(self):
        create_sale(cashier=self.cashier, lines=[(self.product.pk, 1)], payment_method="CARD", payment_reference=next_ref(), customer_id=self.vip.pk)
        create_sale(cashier=self.cashier, lines=[(self.product.pk, 1)], payment_method="CARD", payment_reference=next_ref())
        self.client.force_login(make_user(User.Roles.OWNER))
        resp = self.client.get(reverse("sales:sale_list"), {"customer": self.vip.pk})
        self.assertEqual(len(resp.context["page_obj"]), 1)
        self.assertEqual(resp.context["stats"]["discounts"], Decimal("10.00"))
        self.assertContains(resp, "−₱10.00")
