import io
import zipfile

from django.test import TestCase
from django.urls import reverse

from apps.accounting import reports
from apps.accounts.models import User
from apps.sales.models import Customer
from apps.sales.services import create_sale, record_credit_payment

from .helpers import D, make_user, stocked


def customer(name, limit="0", balance="0", **extra):
    fields = {"id_type": "UMID", "id_number": f"ID-{name}", **extra}
    return Customer.objects.create(name=name, credit_limit=D(limit), credit_balance=D(balance), **fields)


class CustomerCreditReportTests(TestCase):
    def setUp(self):
        self.ana = customer("Ana", limit="1000", balance="0")
        self.ben = customer("Ben", limit="1000")
        product = stocked(qty=20, price="100.00")
        create_sale(cashier=make_user(User.Roles.CASHIER), lines=[(product.pk, 9)], payment_method="CREDIT", customer_id=self.ben.pk)
        record_credit_payment(customer=self.ben, amount="50", method="CASH")
        self.cruz = customer("Cruz", limit="500", balance="650")  # over limit
        self.dee = customer("Dee")  # no credit
        self.eli = customer("Eli", limit="300", id_type="", id_number="")

    def by_name(self, report):
        return {row["customer"].name: row for row in report["customers"]}

    def test_limit_owed_and_remaining(self):
        rows = self.by_name(reports.customer_credit())
        self.assertNotIn("Dee", rows)  # default: customers with credit only
        self.assertEqual((rows["Ana"]["limit"], rows["Ana"]["owes"], rows["Ana"]["remaining"], rows["Ana"]["status"]),
                         (D("1000"), D("0"), D("1000"), "OK"))
        ben = rows["Ben"]
        self.assertEqual((ben["owes"], ben["remaining"], ben["status"]), (D("850.00"), D("150.00"), "Near limit"))
        self.assertEqual(round(ben["used"]), 85)
        self.assertIsNotNone(ben["last_payment"])
        self.assertEqual(ben["days"], 0)
        self.assertEqual((rows["Cruz"]["remaining"], rows["Cruz"]["status"]), (D("-150"), "Over limit"))
        self.assertEqual(rows["Eli"]["status"], "No ID on file")

    def test_totals(self):
        report = reports.customer_credit()
        self.assertEqual(report["total_limit"], D("2800"))
        self.assertEqual(report["total_owes"], D("1500.00"))
        self.assertEqual(report["total_remaining"], D("1450.00"))  # over-limit customers add nothing
        self.assertEqual((report["owing_count"], report["over_limit_count"]), (2, 1))

    def test_filters(self):
        self.assertIn("Dee", self.by_name(reports.customer_credit("all")))
        self.assertEqual(set(self.by_name(reports.customer_credit("owing"))), {"Ben", "Cruz"})
        self.assertEqual(set(self.by_name(reports.customer_credit("all", "cru"))), {"Cruz"})

    def test_page_access_and_exports(self):
        url = reverse("accounting:report_customer_credit")
        for role in (User.Roles.OWNER, User.Roles.CEO, User.Roles.ACCOUNTING):
            self.client.force_login(make_user(role))
            resp = self.client.get(url)
            self.assertContains(resp, "Ben", msg_prefix=role)
            self.assertNotContains(resp, 'name="date_from"')
        self.client.force_login(make_user(User.Roles.ACCOUNTING))
        self.assertContains(self.client.get(url), reverse("sales:credit_list"))  # payment button
        self.assertIn("Credit remaining", self.client.get(url, {"export": "csv"}).content.decode("utf-8-sig"))
        with zipfile.ZipFile(io.BytesIO(self.client.get(url, {"export": "xlsx"}).content)) as zf:
            self.assertIsNone(zf.testzip())
        self.assertContains(self.client.get(url, {"print": "1"}), "window.print()")
        self.client.force_login(make_user(User.Roles.OWNER))
        self.assertNotContains(self.client.get(url), reverse("sales:credit_list") + "?q=")  # read-only
        for role in (User.Roles.CASHIER, User.Roles.INVENTORY):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(url).status_code, 403)

    def test_in_accounting_sidebar(self):
        self.client.force_login(make_user(User.Roles.ACCOUNTING))
        self.assertContains(self.client.get(reverse("dashboard:index")), reverse("accounting:report_customer_credit"))
