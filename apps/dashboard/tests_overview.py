from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounting.tests.helpers import make_product, make_user
from apps.accounting.tests.test_reports import BooksTestMixin
from apps.accounts.models import User


class OwnerOverviewChartTests(BooksTestMixin, TestCase):
    def setUp(self):
        self.build_books()
        # One product out of stock, one low.
        make_product(cost_price="10.00")  # never received: 0 on hand
        self.owner = make_user(User.Roles.OWNER)

    def test_inventory_overview(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("dashboard:index"))
        inv = resp.context["inventory_overview"]
        self.assertEqual(inv["products"], inv["in_stock"] + inv["low"] + inv["out"])
        self.assertGreaterEqual(inv["out"], 1)
        self.assertEqual(inv["status_chart"]["values"], [inv["in_stock"], inv["low"], inv["out"]])
        # Stock value by category adds up to the FIFO stock value card.
        self.assertAlmostEqual(sum(inv["value_chart"]["values"]), float(resp.context["inventory_value"]), places=2)
        self.assertContains(resp, 'id="stockStatusChart"')
        self.assertContains(resp, 'id="stockValueChart"')
        self.assertNotContains(resp, "will be available once")

    def test_accounting_overview(self):
        self.client.force_login(self.owner)
        resp = self.client.get(reverse("dashboard:index"))
        acc = resp.context["accounting_overview"]
        self.assertTrue(acc["ready"])
        trend = acc["trend_chart"]
        self.assertEqual(len(trend["labels"]), 6)
        # The last month matches the month-to-date figures in Sales Overview.
        mtd = resp.context["mtd"]
        self.assertAlmostEqual(trend["net_sales"][-1], float(mtd["net_sales"]), places=2)
        self.assertAlmostEqual(trend["expenses"][-1], float(mtd["expenses"]), places=2)
        self.assertAlmostEqual(trend["net_income"][-1], float(mtd["net_income"]), places=2)
        self.assertAlmostEqual(sum(acc["expense_chart"]["values"]), float(mtd["expenses"]), places=2)
        self.assertGreater(acc["payables"], Decimal("0"))  # the on-account delivery
        self.assertGreater(acc["receivables"], Decimal("0"))  # the credit sale
        self.assertContains(resp, 'id="accountingTrendChart"')
        self.assertContains(resp, 'id="expenseChart"')

    def test_ceo_sees_the_same_cards(self):
        self.client.force_login(make_user(User.Roles.CEO))
        resp = self.client.get(reverse("dashboard:index"))
        self.assertIn("inventory_overview", resp.context)
        self.assertTrue(resp.context["accounting_overview"]["ready"])


class EmptyOverviewTests(TestCase):
    def test_empty_store_shows_messages(self):
        self.client.force_login(make_user(User.Roles.OWNER))
        resp = self.client.get(reverse("dashboard:index"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "No products yet")
