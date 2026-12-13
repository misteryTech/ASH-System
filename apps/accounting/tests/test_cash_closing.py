from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.accounting import services
from apps.accounting.models import AccountingError, CashClosing, JournalEntry
from apps.accounts.models import User
from apps.notifications.models import Notification
from apps.sales.models import Customer
from apps.sales.services import create_sale, record_credit_payment

from .helpers import D, acct, lines, make_user, stocked, today


class CashClosingTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER, first_name="Ana", last_name="Cruz")
        self.accountant = make_user(User.Roles.ACCOUNTING)
        self.owner = make_user(User.Roles.OWNER)
        product = stocked(qty=50, price="100.00")
        # 2 cash sales (300), 1 GCash sale (100)
        for qty in (1, 2):
            create_sale(cashier=self.cashier, lines=[(product.pk, qty)], payment_method="CASH", amount_tendered=D("500"))
        create_sale(cashier=self.cashier, lines=[(product.pk, 1)], payment_method="E_WALLET", payment_reference="GC-0001")
        customer = Customer.objects.create(name="Juan", id_type="UMID", id_number="1", credit_limit=D("1000"), credit_balance=D("100"))
        record_credit_payment(customer=customer, amount="50", method="CASH", user=self.cashier)
        services.record_expense(date=today(), account=acct("6040"), amount="20", paid_from="CASH", payee="Store",
                                drawer_cashier=self.cashier, user=self.accountant)

    def test_expected_cash(self):
        summary = services.drawer_summary(self.cashier, today())
        self.assertEqual(summary["cash_sales"], D("300.00"))
        self.assertEqual(summary["cash_credit_payments"], D("50.00"))
        self.assertEqual(summary["cash_expenses"], D("20.00"))
        self.assertEqual(summary["expected_cash"], D("330.00"))
        self.assertEqual((summary["ewallet_total"], summary["ewallet_count"]), (D("100.00"), 1))
        self.assertEqual(summary["references"]["ewallet"][0][1], "GC-0001")

    def test_short_posts_cash_short_expense(self):
        closing = services.close_cash_drawer(cashier=self.cashier, date=today(), user=self.accountant,
                                             counts={"b100": 3, "c10": 2})  # 320
        self.assertEqual((closing.counted_cash, closing.difference, closing.status_label), (D("320.00"), D("-10.00"), "Short"))
        entry = JournalEntry.objects.get(source_type="CASH_CLOSING", source_id=closing.pk)
        self.assertEqual(lines(entry), {"6070": (D("10.00"), 0), "1010": (0, D("10.00"))})

    def test_over_posts_cash_over_income(self):
        closing = services.close_cash_drawer(cashier=self.cashier, date=today(), user=self.accountant,
                                             counts={"b200": 1, "b100": 1, "b20": 1, "c10": 1, "c5": 1, "c025": 2})  # 335.50
        self.assertEqual(closing.difference, D("5.50"))
        entry = JournalEntry.objects.get(source_type="CASH_CLOSING", source_id=closing.pk)
        self.assertEqual(lines(entry), {"1010": (D("5.50"), 0), "4030": (0, D("5.50"))})

    def test_balanced_posts_nothing(self):
        services.close_cash_drawer(cashier=self.cashier, date=today(), user=self.accountant, counts={"b100": 3, "c10": 3})
        self.assertFalse(JournalEntry.objects.filter(source_type="CASH_CLOSING").exists())

    def test_closed_day_is_locked(self):
        closing = services.close_cash_drawer(cashier=self.cashier, date=today(), user=self.accountant, counts={"b100": 3})
        with self.assertRaisesMessage(AccountingError, "already closed"):
            services.close_cash_drawer(cashier=self.cashier, date=today(), user=self.accountant, counts={"b100": 4})
        closing.notes = "changed"
        with self.assertRaises(ValidationError):
            closing.save()
        with self.assertRaises(ValidationError):
            closing.delete()
        with self.assertRaisesMessage(AccountingError, "already closed"):
            services.record_expense(date=today(), account=acct("6040"), amount="5", paid_from="CASH", payee="x",
                                    drawer_cashier=self.cashier, user=self.accountant)

    def test_alert_when_over_short_above_threshold(self):
        services.close_cash_drawer(cashier=self.cashier, date=today(), user=self.accountant, counts={"b100": 1})  # short 230
        note = Notification.objects.get(recipient=self.owner, category="ACCOUNTING")
        self.assertIn("Cash short", note.title)

    def test_no_alert_below_threshold(self):
        services.close_cash_drawer(cashier=self.cashier, date=today(), user=self.accountant, counts={"b100": 3, "c10": 2})
        self.assertFalse(Notification.objects.filter(category="ACCOUNTING").exists())

    def test_cashier_closes_only_own_drawer(self):
        other = make_user(User.Roles.CASHIER)
        self.client.force_login(other)
        url = reverse("accounting:cash_closing")
        # A cashier cannot pick another cashier: the form closes their own drawer.
        self.client.post(url, {"cashier": self.cashier.pk, "date": today().isoformat(), "b100": "1"})
        self.assertFalse(CashClosing.objects.filter(cashier=self.cashier).exists())
        self.assertTrue(CashClosing.objects.filter(cashier=other).exists())
        # ...and cannot open someone else's closing.
        closing = services.close_cash_drawer(cashier=self.cashier, date=today(), user=self.accountant, counts={"b100": 3})
        self.assertEqual(self.client.get(reverse("accounting:cash_closing_detail", args=[closing.pk])).status_code, 403)

    def test_accounting_closes_any_drawer_from_the_page(self):
        self.client.force_login(self.accountant)
        resp = self.client.post(reverse("accounting:cash_closing"), {
            "cashier": self.cashier.pk, "date": today().isoformat(), "b100": "3", "c10": "3",
        })
        closing = CashClosing.objects.get(cashier=self.cashier)
        self.assertRedirects(resp, reverse("accounting:cash_closing_detail", args=[closing.pk]))
        self.assertEqual(closing.difference, 0)
