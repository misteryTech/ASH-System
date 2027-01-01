"""Wrong values in the address bar (an edited or old link) must not crash a page."""

from django.contrib import admin
from django.test import TestCase
from django.urls import reverse

from apps.accounting.models import JournalEntry
from apps.accounts.models import User
from apps.inventory.tests.helpers import make_product, make_user
from apps.inventory.trash import move_to_trash
from apps.sales.services import create_sale
from apps.sales.tests import stocked_product

DATED = [
    "inventory:stock_incoming_list", "inventory:activity_log_list", "sales:sale_list", "sales:customer_logs",
    "accounting:journal_list", "accounting:expense_list", "accounting:report_trial_balance",
    "accounting:report_income_statement", "accounting:report_balance_sheet", "accounting:report_general_ledger",
    "accounting:report_daily_sales", "accounting:report_ar_aging", "accounting:report_ap_aging",
    "accounting:report_expense_summary", "accounting:report_cash_closings",
]
NUMBERED = [
    ("inventory:product_list", "category"), ("inventory:catalog", "category"), ("inventory:catalog", "brand"),
    ("inventory:low_stock_list", "category"), ("inventory:stock_incoming_list", "supplier"),
    ("inventory:activity_log_list", "user"), ("sales:sale_list", "cashier"), ("sales:sale_list", "customer"),
    ("sales:pos", "order"), ("accounting:expense_list", "account"), ("accounting:bill_list", "supplier"),
    ("accounting:cash_closing", "cashier"), ("accounting:report_general_ledger", "account"),
]


class BadInputTests(TestCase):
    def setUp(self):
        self.client.force_login(make_user(User.Roles.ADMIN))

    def assertOpens(self, name, **params):
        with self.subTest(page=name, **params):
            self.assertEqual(self.client.get(reverse(name), params).status_code, 200)

    def test_impossible_dates(self):
        for name in DATED:
            self.assertOpens(name, date_from="2026-02-30", date_to="2026-99-99")
        self.assertOpens("accounting:cash_closing", date="2026-02-30")

    def test_filters_that_are_not_numbers(self):
        for name, key in NUMBERED:
            for value in ("abc", "²"):
                self.assertOpens(name, **{key: value})
        # A new variation of nothing: not found, but no crash.
        page = self.client.get(reverse("inventory:product_create"), {"variation_of": "²"})
        self.assertEqual(page.status_code, 404)


class DjangoAdminTests(TestCase):
    """The technical admin pages (/admin/)."""

    def setUp(self):
        self.admin = make_user(User.Roles.ADMIN, is_staff=True, is_superuser=True)
        self.client.force_login(self.admin)

    def test_every_list_opens_with_records(self):
        sale_product = stocked_product()
        create_sale(cashier=self.admin, lines=[(sale_product.pk, 1)], payment_method="CASH", amount_tendered=1000)
        for model in admin.site._registry:
            url = reverse(f"admin:{model._meta.app_label}_{model._meta.model_name}_changelist")
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_products_cannot_bypass_the_trash_or_fifo(self):
        product, trashed = make_product(), make_product()
        move_to_trash([trashed], self.admin)
        page = self.client.get(reverse("admin:inventory_product_changelist"))
        self.assertContains(page, product.sku)
        self.assertNotContains(page, trashed.sku)
        self.assertEqual(self.client.post(reverse("admin:inventory_product_delete", args=[product.pk])).status_code, 403)
        edit = self.client.get(reverse("admin:inventory_product_change", args=[product.pk]))
        self.assertNotContains(edit, 'name="quantity_on_hand"')


class NoDeadLinkTests(TestCase):
    """Pages don't link to what the person may not open."""

    def test_products_page(self):
        for role, shown in ((User.Roles.INVENTORY, True), (User.Roles.ACCOUNTING, False)):
            self.client.force_login(make_user(role))
            page = self.client.get(reverse("inventory:product_list")).content.decode()
            self.assertEqual(f'href="{reverse("inventory:category_list")}" class="btn' in page, shown, role)

    def test_ledger_links_to_batches(self):
        batch = stocked_product().batches.get()
        entry = JournalEntry.objects.get(source_type="STOCK_RECEIPT", source_id=batch.pk)
        for role, shown in ((User.Roles.OWNER, True), (User.Roles.ACCOUNTING, False)):
            self.client.force_login(make_user(role))
            page = self.client.get(reverse("accounting:journal_detail", args=[entry.pk]))
            self.assertEqual(reverse("inventory:stock_batch_detail", args=[batch.pk]) in page.content.decode(), shown, role)
