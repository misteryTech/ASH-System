import datetime
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.accounting import services
from apps.accounting.models import JournalEntry, SupplierBill
from apps.accounts.models import User
from apps.inventory.stock_fifo import MovementType, consume_from_batch
from apps.notifications.models import Notification
from apps.notifications.services import check_accounting_alerts
from apps.sales.models import Customer, Sale
from apps.sales.services import create_sale, record_credit_payment

from .helpers import D, acct, make_supplier, make_user, stocked, today


class PermissionTests(TestCase):
    PAGES = ["reports", "report_trial_balance", "journal_list", "expense_list", "bill_list", "cash_closing",
             "journal_create", "settings", "account_create"]

    def access(self, role):
        user = make_user(role)
        self.client.force_login(user)
        return {name: self.client.get(reverse(f"accounting:{name}")).status_code for name in self.PAGES}

    def test_access_per_role(self):
        R = User.Roles
        ok, no = 200, 403
        expected = {
            R.OWNER: dict(reports=ok, report_trial_balance=ok, journal_list=ok, expense_list=ok, bill_list=ok,
                          cash_closing=ok, journal_create=no, settings=no, account_create=no),
            R.CEO: dict(reports=ok, report_trial_balance=ok, journal_list=ok, expense_list=ok, bill_list=ok,
                        cash_closing=ok, journal_create=no, settings=no, account_create=no),
            R.ACCOUNTING: dict(reports=ok, report_trial_balance=ok, journal_list=ok, expense_list=ok, bill_list=ok,
                               cash_closing=ok, journal_create=ok, settings=no, account_create=no),
            R.CASHIER: dict(reports=no, report_trial_balance=no, journal_list=no, expense_list=no, bill_list=no,
                            cash_closing=ok, journal_create=no, settings=no, account_create=no),
            R.INVENTORY: {name: no for name in self.PAGES},
            R.ADMIN: {name: ok for name in self.PAGES},
        }
        for role, pages in expected.items():
            self.assertEqual(self.access(role), pages, role)

    def test_owner_is_read_only(self):
        self.client.force_login(make_user(User.Roles.OWNER))
        resp = self.client.post(reverse("accounting:expense_list"), {
            "date": today().isoformat(), "account": acct("6010").pk, "amount": "10", "paid_from": "CASH", "payee": "x",
        })
        self.assertEqual(resp.status_code, 403)
        resp = self.client.post(reverse("accounting:cash_closing"), {"date": today().isoformat(), "b100": "1"})
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(JournalEntry.objects.filter(source_type="EXPENSE").exists())

    def test_accounting_records_expense_from_page(self):
        self.client.force_login(make_user(User.Roles.ACCOUNTING))
        self.client.post(reverse("accounting:expense_list"), {
            "date": today().isoformat(), "account": acct("6020").pk, "amount": "850.50", "paid_from": "CASH", "payee": "Water",
        })
        self.assertTrue(JournalEntry.objects.filter(source_type="EXPENSE").exists())

    def test_manual_entry_page_posts_balanced_entry(self):
        self.client.force_login(make_user(User.Roles.ACCOUNTING))
        resp = self.client.post(reverse("accounting:journal_create"), {
            "date": today().isoformat(), "description": "Adjust", "action": "post",
            "account": [acct("6090").pk, acct("1010").pk], "debit": ["25", ""], "credit": ["", "25"], "memo": ["", ""],
        })
        entry = JournalEntry.objects.get(source_type="MANUAL")
        self.assertRedirects(resp, reverse("accounting:journal_detail", args=[entry.pk]))
        self.assertEqual(entry.status, "POSTED")

    def test_sidebar_accounting_group_follows_permissions(self):
        for role, shown in [(User.Roles.ACCOUNTING, True), (User.Roles.OWNER, True), (User.Roles.CASHIER, True),
                            (User.Roles.INVENTORY, False)]:
            self.client.force_login(make_user(role))
            resp = self.client.get(reverse("dashboard:index"))
            (self.assertContains if shown else self.assertNotContains)(resp, 'id="accounting-nav"', msg_prefix=role)

    def test_new_permissions_on_roles_page(self):
        self.client.force_login(make_user(User.Roles.ADMIN))
        resp = self.client.get(reverse("accounts:role_permissions"))
        for label in ["View financial reports", "Record expenses", "Manage payables", "Cash closing (own drawer)",
                      "Cash closing (all cashiers)", "Manual journal entries", "Chart of accounts &amp; periods"]:
            self.assertContains(resp, label)

    def test_system_account_type_is_locked(self):
        self.client.force_login(make_user(User.Roles.ADMIN))
        cash = acct("1010")
        self.client.post(reverse("accounting:account_edit", args=[cash.pk]), {
            "code": "1010", "name": "Cash", "type": "EXPENSE", "normal_balance": "CREDIT", "is_active": "on",
        })
        cash.refresh_from_db()
        self.assertEqual((cash.type, cash.name), ("ASSET", "Cash"))


class BackfillTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        product = stocked(qty=20)
        create_sale(cashier=self.cashier, lines=[(product.pk, 2)], payment_method="CASH", amount_tendered=D("500"))
        customer = Customer.objects.create(name="C", id_type="UMID", id_number="1", credit_limit=D("1000"), credit_balance=D("100"))
        record_credit_payment(customer=customer, amount="30", method="CASH")
        consume_from_batch(product.batches.first(), 1, MovementType.EXPIRED)
        self.expected = JournalEntry.objects.count()  # 4: receipt, sale, payment, loss
        # Pretend these were recorded before the accounting module existed.
        JournalEntry.objects.all().delete()

    def run_backfill(self, *extra):
        out = StringIO()
        call_command("backfill_journal_entries", "--from", (today() - datetime.timedelta(days=1)).isoformat(), *extra, stdout=out, stderr=StringIO())
        return out.getvalue()

    def test_backfill_creates_missing_entries_once(self):
        self.assertEqual(self.expected, 4)
        dry = self.run_backfill("--dry-run")
        self.assertIn("dry run", dry)
        self.assertEqual(JournalEntry.objects.count(), 0)
        first = self.run_backfill()
        self.assertEqual(JournalEntry.objects.count(), 4)
        self.assertIn("Sales: 1 created", first)
        second = self.run_backfill()
        self.assertEqual(JournalEntry.objects.count(), 4)
        self.assertIn("Sales: 0 created, 1 already in the books", second)
        self.assertIn("Stock losses: 0 created, 1 already in the books", second)

    def test_seed_command_is_safe_to_rerun(self):
        out = StringIO()
        call_command("seed_chart_of_accounts", stdout=out)
        self.assertIn("0 account(s) added", out.getvalue())


class AccountingAlertTests(TestCase):
    def setUp(self):
        self.owner = make_user(User.Roles.OWNER)
        self.accountant = make_user(User.Roles.ACCOUNTING)

    def test_bill_due_and_overdue_alerts_without_duplicates(self):
        supplier = make_supplier()
        services.create_bill(supplier=supplier, bill_number="DUE", bill_date=today(), due_date=today() + datetime.timedelta(days=2),
                             amount="100", debit_account=acct("1200"), user=self.accountant)
        late = services.create_bill(supplier=supplier, bill_number="LATE", bill_date=today() - datetime.timedelta(days=40),
                                    due_date=today() - datetime.timedelta(days=10), amount="100", debit_account=acct("1200"),
                                    user=self.accountant)
        check_accounting_alerts()
        check_accounting_alerts()
        titles = sorted(Notification.objects.filter(recipient=self.owner, category="ACCOUNTING", title__startswith="Supplier bill").values_list("title", flat=True))
        self.assertEqual(len(titles), 2)
        self.assertTrue(any("overdue" in t and "LATE" in t for t in titles))
        self.assertTrue(any("due in 2 day(s)" in t for t in titles))
        services.pay_bill(bill=late, date=today(), amount="100", paid_from="CASH", user=self.accountant)
        self.assertEqual(SupplierBill.objects.get(pk=late.pk).status, "PAID")

    def test_credit_overdue_alert(self):
        product = stocked(qty=5)
        customer = Customer.objects.create(name="Late Payer", id_type="UMID", id_number="1", credit_limit=D("1000"))
        sale = create_sale(cashier=make_user(User.Roles.CASHIER), lines=[(product.pk, 1)], payment_method="CREDIT", customer_id=customer.pk)
        check_accounting_alerts()
        self.assertFalse(Notification.objects.filter(title__contains="Late Payer").exists())
        Sale.objects.filter(pk=sale.pk).update(created_at=sale.created_at - datetime.timedelta(days=31))
        check_accounting_alerts()
        check_accounting_alerts()
        self.assertEqual(Notification.objects.filter(recipient=self.owner, title="Store credit overdue: Late Payer").count(), 1)

    def test_unclosed_period_alert(self):
        last_month = today().replace(day=1) - datetime.timedelta(days=1)
        services.create_entry(date=last_month, description="x", user=self.accountant,
                              lines=[(acct("1010"), "1", 0, ""), (acct("3010"), 0, "1", "")])
        check_accounting_alerts(today=last_month + datetime.timedelta(days=3))
        self.assertFalse(Notification.objects.filter(title__contains="is not closed").exists())
        check_accounting_alerts(today=last_month + datetime.timedelta(days=6))
        self.assertTrue(Notification.objects.filter(recipient=self.owner, title=f"{last_month:%B %Y} is not closed yet").exists())
        services.close_period(services.period_for(last_month), self.accountant)
