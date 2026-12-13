import datetime
import io
import zipfile

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounting import reports, services
from apps.accounts.models import User
from apps.inventory.stock_fifo import MovementType, consume_from_batch, receive_stock
from apps.sales.models import Customer, Sale
from apps.sales.services import create_sale, record_credit_payment

from .helpers import D, acct, make_product, make_supplier, make_user, stocked, today


class BooksTestMixin:
    """A month of typical activity in every module."""

    def build_books(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.accountant = make_user(User.Roles.ACCOUNTING)
        self.inv = make_user(User.Roles.INVENTORY)
        services.save_opening_balances(date=today() - datetime.timedelta(days=40), user=self.accountant, lines=[
            (acct("1010"), "5000", 0, ""), (acct("1020"), "20000", 0, ""), (acct("3010"), 0, "25000", ""),
        ])
        product = make_product(cost_price="40.00", selling_price=D("100.00"))
        receive_stock(product=product, quantity=5, unit_cost=D("40.00"), date_received=today() - datetime.timedelta(days=3), user=self.inv)
        batch = receive_stock(product=product, quantity=10, unit_cost=D("55.00"), date_received=today(), user=self.inv,
                              supplier=make_supplier(), payment_terms="ON_ACCOUNT")
        vip = Customer.objects.create(name="VIP", is_vip=True, discount_percent=D("10"))
        credit = Customer.objects.create(name="Credit", id_type="UMID", id_number="1", credit_limit=D("5000"))
        create_sale(cashier=self.cashier, lines=[(product.pk, 3)], payment_method="CASH", amount_tendered=D("300"))
        create_sale(cashier=self.cashier, lines=[(product.pk, 2)], payment_method="CASH", amount_tendered=D("200"), customer_id=vip.pk)
        create_sale(cashier=self.cashier, lines=[(product.pk, 2)], payment_method="CARD", payment_reference="CARD-1",
                    manual_discount={"type": "AMOUNT", "value": "15", "reason": "Promo"})
        create_sale(cashier=self.cashier, lines=[(product.pk, 1)], payment_method="CREDIT", customer_id=credit.pk)
        record_credit_payment(customer=credit, amount="40", method="CASH", user=self.cashier)
        services.record_expense(date=today(), account=acct("6010"), amount="3000", paid_from="BANK", payee="Landlord", user=self.accountant)
        consume_from_batch(batch, 1, MovementType.DAMAGED, user=self.inv)
        services.close_cash_drawer(cashier=self.cashier, date=today(), user=self.accountant, counts={"b500": 1})
        self.product = product


class ReportTests(BooksTestMixin, TestCase):
    def setUp(self):
        self.build_books()

    def test_trial_balance_totals_equal(self):
        tb = reports.trial_balance(today().replace(day=1), today())
        self.assertTrue(tb["balanced"])
        self.assertEqual(tb["total_debit"], tb["total_credit"])
        self.assertGreater(tb["total_debit"], 0)

    def test_balance_sheet_balances(self):
        bs = reports.balance_sheet(today())
        self.assertTrue(bs["balanced"])
        self.assertEqual(bs["total_assets"], bs["total_liabilities"] + bs["total_equity"])
        self.assertEqual(bs["current_income"], reports.net_income(datetime.date(today().year, 1, 1), today()))

    def test_income_statement_matches_sales_history(self):
        statement = reports.income_statement(today(), today())
        owner = make_user(User.Roles.OWNER)
        self.client.force_login(owner)
        resp = self.client.get(reverse("sales:sale_list"), {"date_from": today().isoformat(), "date_to": today().isoformat()})
        stats = resp.context["stats"]
        self.assertEqual(statement["net_sales"], stats["revenue"])
        self.assertEqual(statement["gross_profit"], stats["profit"])
        self.assertEqual(statement["discounts"], stats["discounts"])
        # Expenses: rent 3000, damaged stock 55, cash short/over from the closing.
        self.assertIn(acct("6010"), [a for a, _ in statement["expenses"]])
        self.assertEqual(statement["net_income"],
                         statement["gross_profit"] + statement["total_other_income"] - statement["total_expenses"])

    def test_daily_sales_ties_to_sales(self):
        daily = reports.daily_sales(today(), today())
        self.assertEqual(daily["grand_total"], sum(s.total for s in Sale.objects.all()))
        self.assertEqual(daily["total_count"], Sale.objects.count())

    def test_general_ledger_running_balance(self):
        gl = reports.general_ledger(acct("1010"), None, today())
        self.assertEqual(gl["closing"], services.balance_of(acct("1010")))
        self.assertEqual(gl["lines"][-1]["balance"], gl["closing"])

    def test_ar_aging_buckets(self):
        sale = Sale.objects.get(payment_method="CREDIT")
        Sale.objects.filter(pk=sale.pk).update(created_at=timezone.now() - datetime.timedelta(days=45))
        aging = reports.ar_aging(today())
        row = aging["customers"][0]
        self.assertEqual(row["balance"], sale.total - D("40.00"))
        self.assertEqual(row["buckets"][2], sale.total - D("40.00"))  # 31-60 days

    def test_ap_aging(self):
        aging = reports.ap_aging(today() + datetime.timedelta(days=45))
        self.assertEqual(aging["grand_total"], D("550.00"))
        self.assertEqual(aging["suppliers"][0]["buckets"][1], D("550.00"))  # 15 days past the 30-day due date

    def test_expense_summary(self):
        summary = reports.expense_summary(today().replace(day=1), today())
        rent = next(row for row in summary["accounts"] if row["account"].code == "6010")
        self.assertEqual(rent["total"], D("3000.00"))
        self.assertNotIn("5010", [row["account"].code for row in summary["accounts"]])

    def test_report_pages_print_and_export(self):
        self.client.force_login(self.accountant)
        for name in ["report_trial_balance", "report_income_statement", "report_balance_sheet", "report_general_ledger",
                     "report_daily_sales", "report_ar_aging", "report_ap_aging", "report_expense_summary", "report_cash_closings"]:
            url = reverse(f"accounting:{name}")
            self.assertEqual(self.client.get(url).status_code, 200, name)
            self.assertContains(self.client.get(url, {"print": "1"}), "window.print()")
            csv_resp = self.client.get(url, {"export": "csv"})
            self.assertEqual(csv_resp["Content-Type"], "text/csv; charset=utf-8", name)
            xlsx = self.client.get(url, {"export": "xlsx"})
            with zipfile.ZipFile(io.BytesIO(xlsx.content)) as zf:
                self.assertIn("xl/worksheets/sheet1.xml", zf.namelist())
                self.assertIsNone(zf.testzip())

    def test_journal_detail_pages_render(self):
        from apps.accounting.models import JournalEntry

        self.client.force_login(self.accountant)
        for entry in JournalEntry.objects.all():
            self.assertEqual(self.client.get(reverse("accounting:journal_detail", args=[entry.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("accounting:journal_list"), {"date_from": ""}).status_code, 200)


class DashboardTests(BooksTestMixin, TestCase):
    def setUp(self):
        self.build_books()

    def test_accounting_dashboard_has_real_figures(self):
        self.client.force_login(self.accountant)
        resp = self.client.get(reverse("dashboard:index"))
        self.assertNotContains(resp, "Phase 4")
        self.assertEqual(resp.context["today_sales_total"], sum(s.total for s in Sale.objects.all()))
        self.assertEqual(resp.context["drawers"][0]["closing"].counted_cash, D("500.00"))
        self.assertEqual(resp.context["mtd"]["net_income"], reports.month_to_date()["net_income"])

    def test_owner_dashboard_sales_overview(self):
        self.client.force_login(make_user(User.Roles.CEO))
        resp = self.client.get(reverse("dashboard:index"))
        self.assertNotContains(resp, "Phase 3")
        self.assertContains(resp, "salesTrendChart")
        self.assertEqual(len(resp.context["trend_values"]), 30)
        self.assertEqual(resp.context["trend_values"][-1], float(sum(s.total for s in Sale.objects.all())))
