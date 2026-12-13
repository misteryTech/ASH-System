import datetime
import itertools
import json
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import RolePermission, User
from apps.inventory.models import BatchConsumption, InventoryActivityLog
from apps.inventory.stock_fifo import receive_stock
from apps.inventory.tests.helpers import make_product, make_user

from .models import Sale
from .services import SaleError, create_sale

TODAY = datetime.date.today()
_refs = itertools.count(1000001)


def next_ref():
    """A fresh GCash / card transaction number for tests that don't care which."""
    return f"TXN{next(_refs)}"


def stocked_product(qty=10, cost="40.00", price="100.00", **extra):
    product = make_product(cost_price=cost, selling_price=Decimal(price), **extra)
    user = make_user(User.Roles.INVENTORY)
    receive_stock(product=product, quantity=qty, unit_cost=Decimal(cost), date_received=TODAY, user=user)
    product.refresh_from_db()
    return product


class CreateSaleTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER, first_name="Ana", last_name="Cruz")

    def test_sale_deducts_stock_fifo_and_records_cost(self):
        product = make_product(cost_price="40.00", selling_price=Decimal("100.00"))
        inv = make_user(User.Roles.INVENTORY)
        receive_stock(product=product, quantity=3, unit_cost=Decimal("40.00"),
                      date_received=TODAY - datetime.timedelta(days=5), user=inv)
        receive_stock(product=product, quantity=5, unit_cost=Decimal("50.00"), date_received=TODAY, user=inv)

        sale = create_sale(cashier=self.cashier, lines=[(product.pk, 4)], payment_method="CASH",
                           amount_tendered=Decimal("500"))

        product.refresh_from_db()
        self.assertEqual(product.quantity_on_hand, 4)
        self.assertEqual(sale.total, Decimal("400.00"))
        self.assertEqual(sale.change_due, Decimal("100.00"))
        self.assertEqual(sale.cost_total, Decimal("170.00"))  # 3 × 40 (oldest) + 1 × 50
        self.assertEqual(sale.gross_profit, Decimal("230.00"))
        self.assertEqual(sale.cashier_name, "Ana Cruz")
        self.assertRegex(sale.receipt_number, rf"^OR-\d{{8}}-{sale.pk:06d}$")
        item = sale.items.get()
        self.assertEqual((item.quantity, item.unit_price, item.line_total, item.cost_total),
                         (4, Decimal("100.00"), Decimal("400.00"), Decimal("170.00")))
        self.assertEqual(
            set(BatchConsumption.objects.values_list("movement_type", "reference")),
            {("SALE", sale.receipt_number)},
        )
        self.assertTrue(InventoryActivityLog.objects.filter(
            action=InventoryActivityLog.Action.STOCK_DEDUCTED, remarks__contains=sale.receipt_number
        ).exists())

    def test_discounted_price_is_used_when_lower(self):
        product = stocked_product(discounted_price=Decimal("80.00"))
        sale = create_sale(cashier=self.cashier, lines=[(product.pk, 2)], payment_method="CARD", payment_reference=next_ref())
        self.assertEqual(sale.total, Decimal("160.00"))
        self.assertEqual(sale.amount_tendered, Decimal("160.00"))
        self.assertEqual(sale.change_due, Decimal("0.00"))

    def test_duplicate_lines_are_merged(self):
        product = stocked_product()
        sale = create_sale(cashier=self.cashier, lines=[(product.pk, 1), (str(product.pk), "2")],
                           payment_method="E_WALLET", payment_reference=next_ref())
        self.assertEqual(sale.items.get().quantity, 3)

    def test_rejections_change_nothing(self):
        product = stocked_product(qty=2)
        inactive = stocked_product(is_active=False)
        cases = [
            ([(product.pk, 3)], "CASH", Decimal("1000"), "Not enough stock"),
            ([(inactive.pk, 1)], "CASH", Decimal("1000"), "no longer for sale"),
            ([(product.pk, 1)], "CASH", Decimal("50"), "less than the total"),
            ([(product.pk, 1)], "CASH", None, "Enter the cash received"),
            ([(product.pk, 1)], "BITCOIN", None, "payment method"),
            ([], "CASH", Decimal("100"), "empty"),
            ([(999999, 1)], "CASH", Decimal("100"), "no longer exist"),
            ([("abc", 1)], "CASH", Decimal("100"), "invalid item"),
        ]
        for lines, method, tendered, message in cases:
            with self.subTest(message):
                with self.assertRaisesMessage(SaleError, message):
                    create_sale(cashier=self.cashier, lines=lines, payment_method=method, amount_tendered=tendered)
        product.refresh_from_db()
        self.assertEqual(product.quantity_on_hand, 2)
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(BatchConsumption.objects.exists())

    def test_failure_on_second_item_rolls_back_the_first(self):
        first, second = stocked_product(qty=5), stocked_product(qty=1)
        with self.assertRaises(SaleError):
            create_sale(cashier=self.cashier, lines=[(first.pk, 2), (second.pk, 2)], payment_method="CARD", payment_reference=next_ref())
        first.refresh_from_db()
        self.assertEqual(first.quantity_on_hand, 5)
        self.assertFalse(Sale.objects.exists())


class PosViewTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.product = stocked_product(qty=5, name="Brake Pad Front")

    def checkout(self, cart, **extra):
        data = {"cart": json.dumps(cart), "payment_method": "CASH", "amount_tendered": "1000", **extra}
        return self.client.post(reverse("sales:checkout"), data)

    def test_pos_page_lists_sellable_products(self):
        stocked_product(name="Hidden Inactive", is_active=False)
        make_product(name="No Price Yet", selling_price=Decimal("0"))
        self.client.force_login(self.cashier)
        resp = self.client.get(reverse("sales:pos"))
        self.assertEqual(resp.status_code, 200)
        names = [p["name"] for p in resp.context["products_data"]]
        self.assertIn("Brake Pad Front", names)
        self.assertNotIn("Hidden Inactive", names)
        self.assertNotIn("No Price Yet", names)
        self.assertContains(resp, "<span>Point of Sale</span>")

    def test_checkout_then_receipt(self):
        self.client.force_login(self.cashier)
        resp = self.checkout([{"id": self.product.pk, "qty": 2}])
        sale = Sale.objects.get()
        self.assertRedirects(resp, reverse("sales:receipt", args=[sale.pk]) + "?new=1")
        receipt = self.client.get(reverse("sales:receipt", args=[sale.pk]) + "?new=1")
        self.assertContains(receipt, sale.receipt_number)
        self.assertContains(receipt, "Brake Pad Front")
        self.assertContains(receipt, "₱200.00")
        self.assertContains(receipt, "₱800.00")  # change
        self.assertContains(receipt, f'localStorage.removeItem("pos-cart:{self.cashier.pk}")')

    def test_browser_price_is_ignored(self):
        self.client.force_login(self.cashier)
        self.checkout([{"id": self.product.pk, "qty": 1, "price": "0.01"}])
        self.assertEqual(Sale.objects.get().total, Decimal("100.00"))

    def test_rejected_checkout_returns_to_pos_with_message(self):
        self.client.force_login(self.cashier)
        resp = self.checkout([{"id": self.product.pk, "qty": 99}], amount_tendered="99999")
        self.assertRedirects(resp, reverse("sales:pos"), fetch_redirect_response=False)
        page = self.client.get(reverse("sales:pos"))
        self.assertContains(page, "Not enough stock")
        self.assertFalse(Sale.objects.exists())
        self.assertRedirects(self.checkout("garbage"), reverse("sales:pos"), fetch_redirect_response=False)

    def test_who_can_sell(self):
        url = reverse("sales:pos")
        for role in (User.Roles.OWNER, User.Roles.CEO, User.Roles.INVENTORY, User.Roles.ACCOUNTING):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(url).status_code, 403, role)
            self.assertEqual(self.checkout([{"id": self.product.pk, "qty": 1}]).status_code, 403, role)
        self.client.force_login(make_user(User.Roles.ADMIN))
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_selling_can_be_given_to_another_role(self):
        RolePermission.objects.create(role=User.Roles.INVENTORY, permission=RolePermission.Permission.POS_SELL)
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertEqual(self.client.get(reverse("sales:pos")).status_code, 200)


class SalesHistoryTests(TestCase):
    def setUp(self):
        self.product = stocked_product(qty=20)
        self.ana = make_user(User.Roles.CASHIER)
        self.ben = make_user(User.Roles.CASHIER)
        self.ana_sale = create_sale(cashier=self.ana, lines=[(self.product.pk, 1)], payment_method="CARD", payment_reference=next_ref())
        self.ben_sale = create_sale(cashier=self.ben, lines=[(self.product.pk, 2)], payment_method="CARD", payment_reference=next_ref())

    def test_cashier_sees_only_own_sales_and_no_profit(self):
        self.client.force_login(self.ana)
        resp = self.client.get(reverse("sales:sale_list"))
        self.assertEqual(list(resp.context["page_obj"]), [self.ana_sale])
        self.assertNotContains(resp, "Gross Profit")
        self.assertEqual(self.client.get(reverse("sales:receipt", args=[self.ana_sale.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("sales:receipt", args=[self.ben_sale.pk])).status_code, 403)

    def test_owner_sees_all_sales_with_totals_and_profit(self):
        self.client.force_login(make_user(User.Roles.OWNER))
        resp = self.client.get(reverse("sales:sale_list"))
        self.assertEqual(set(resp.context["page_obj"]), {self.ana_sale, self.ben_sale})
        self.assertEqual(resp.context["stats"]["revenue"], Decimal("300.00"))  # 3 × ₱100
        self.assertEqual(resp.context["stats"]["profit"], Decimal("180.00"))  # cost ₱40 each
        self.assertContains(resp, "Gross Profit")
        filtered = self.client.get(reverse("sales:sale_list"), {"cashier": self.ben.pk})
        self.assertEqual(list(filtered.context["page_obj"]), [self.ben_sale])
        self.assertEqual(self.client.get(reverse("sales:receipt", args=[self.ana_sale.pk])).status_code, 200)

    def test_no_sales_access_for_inventory(self):
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertEqual(self.client.get(reverse("sales:sale_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("sales:receipt", args=[self.ana_sale.pk])).status_code, 403)

    def test_cashier_dashboard_shows_today(self):
        self.client.force_login(self.ben)
        resp = self.client.get(reverse("dashboard:index"))
        self.assertEqual(resp.context["my_sales_today"]["count"], 1)
        self.assertEqual(resp.context["my_sales_today"]["items"], 2)
        self.assertContains(resp, "Open POS")


class PosLayoutTests(TestCase):
    def test_pos_has_no_title_bar_or_footer_and_a_floating_cart(self):
        self.client.force_login(make_user(User.Roles.CASHIER))
        resp = self.client.get(reverse("sales:pos"))
        html = resp.content.decode()
        self.assertNotIn('class="pagetitle"', html)
        self.assertNotIn('id="footer"', html)
        self.assertIn("pos-search-card", html)
        self.assertIn("max-height: calc(100vh - var(--pos-top) - 12px)", html)

    def test_other_pages_keep_their_title_bar_and_footer(self):
        self.client.force_login(make_user(User.Roles.CASHIER))
        html = self.client.get(reverse("dashboard:index")).content.decode()
        self.assertIn('class="pagetitle"', html)
        self.assertIn('id="footer"', html)


class PosCartWindowTests(TestCase):
    def test_items_live_in_a_window_and_panel_shows_a_summary(self):
        self.client.force_login(make_user(User.Roles.CASHIER))
        html = self.client.get(reverse("sales:pos")).content.decode()
        self.assertIn('id="cartItemsModal"', html)
        self.assertIn('id="pos-cart-summary"', html)
        self.assertIn('data-bs-target="#cartItemsModal"', html)
        # the item list is inside the window, after the panel's Complete Sale button
        self.assertGreater(html.index('id="pos-cart-items"'), html.index('id="pos-submit"'))
        self.assertGreater(html.index('id="pos-cart-items"'), html.index('id="cartItemsModal"'))
