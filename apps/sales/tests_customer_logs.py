import io
import zipfile
from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from apps.accounting import reports
from apps.accounting.models import JournalEntry
from apps.accounts.models import User
from apps.inventory.models import Product
from apps.inventory.tests.helpers import make_user
from apps.sales import customer_log
from apps.sales.models import CreditPayment, Customer, CustomerLog, Sale

D = Decimal


class CustomerFormLoggingTests(TestCase):
    def setUp(self):
        self.owner = make_user(User.Roles.ADMIN)
        self.client.force_login(self.owner)

    def post(self, url, **data):
        base = {"name": "Nina Cruz", "phone": "0917", "email": "", "address": "", "notes": "",
                "id_type": "PHILSYS", "id_number": "1234", "credit_limit": "1000", "discount_percent": "0", "is_active": "on"}
        base.update(data)
        return self.client.post(url, {k: v for k, v in base.items() if v is not None})

    def test_register_and_changes_are_logged(self):
        self.post(reverse("sales:customer_create"))
        customer = Customer.objects.get(name="Nina Cruz")
        log = customer.logs.get()
        self.assertEqual(log.action, CustomerLog.Action.REGISTERED)
        self.assertIn("credit limit ₱1,000.00", log.description)
        self.assertEqual(log.user, self.owner)

        url = reverse("sales:customer_edit", args=[customer.pk])
        self.post(url, credit_limit="2500", phone="0999")
        change = customer.logs.order_by("-pk").first()
        self.assertEqual(change.action, CustomerLog.Action.CREDIT_LIMIT)
        self.assertEqual(change.description, "Credit limit ₱1,000.00 → ₱2,500.00 (+1 other change)")
        self.assertIn({"field": "Phone", "old": "0917", "new": "0999"}, change.changes)

        self.post(url, credit_limit="2500", phone="0999")  # nothing changed
        self.assertEqual(customer.logs.count(), 2)

        self.post(url, credit_limit="2500", phone="0999", is_active=None)
        self.assertEqual(customer.logs.order_by("-pk").first().description, "Deactivated")


class CustomerLogPageTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("demo_customers", stdout=io.StringIO())

    def test_demo_data_matches_credit_report(self):
        rows = {r["customer"].name: r for r in reports.customer_credit("all")["customers"]}
        self.assertEqual(rows["Jose Reyes"]["status"], "Near limit")
        self.assertEqual(rows["Ana Dizon"]["status"], "Over limit")
        self.assertEqual(rows["Carlo Villanueva"]["status"], "No ID on file")
        self.assertEqual(rows["Pedro Bautista"]["status"], "Inactive")
        self.assertEqual(rows["Ramon Cruz"]["owes"], D("0"))
        self.assertEqual(rows["Liza Mendoza"]["status"], "No credit")
        # The balance after the last event equals what the customer owes.
        for c in Customer.objects.filter(credit_limit__gt=0):
            money = [e for e in customer_log.events(customer=c) if e["balance"] is not None]
            if money:
                self.assertEqual(money[0]["balance"], c.credit_balance, c.name)
        self.assertFalse(JournalEntry.objects.exists())
        self.assertFalse(Product.objects.get(sku="DEMO-SAMPLE-ITEM").is_active)

    def test_customer_log_page(self):
        ana = Customer.objects.get(name="Ana Dizon")
        self.client.force_login(make_user(User.Roles.ACCOUNTING))
        resp = self.client.get(reverse("sales:customer_log", args=[ana.pk]))
        self.assertContains(resp, "Credit limit ₱4,000.00 → ₱1,500.00")
        self.assertContains(resp, "Credit purchase")
        self.assertContains(resp, "Payment")
        self.assertEqual(len(resp.context["page_obj"].object_list), 4)  # registered, charge, limit, payment
        only = self.client.get(reverse("sales:customer_log", args=[ana.pk]), {"type": "payment"})
        self.assertEqual([r["kind"] for r in only.context["page_obj"]], ["payment"])

    def test_all_customers_page_filters_and_exports(self):
        self.client.force_login(make_user(User.Roles.OWNER))
        url = reverse("sales:customer_logs")
        resp = self.client.get(url)  # last 30 days by default
        names = {r["customer"].name for r in resp.context["page_obj"]}
        self.assertIn("Grace Ramos", names)
        self.assertTrue(all(r["at"].date() >= resp.context["date_from"] for r in resp.context["page_obj"]))
        resp = self.client.get(url, {"q": "grace", "date_from": "", "date_to": ""})
        self.assertEqual({r["customer"].name for r in resp.context["page_obj"]}, {"Grace Ramos"})
        self.assertEqual(len(resp.context["page_obj"].object_list), 5)
        csv = self.client.get(url, {"q": "grace", "date_from": "", "date_to": "", "export": "csv"}).content.decode("utf-8-sig")
        self.assertIn("Credit limit: ₱2,000.00 → ₱3,500.00", csv)
        with zipfile.ZipFile(io.BytesIO(self.client.get(url, {"export": "xlsx"}).content)) as zf:
            self.assertIsNone(zf.testzip())

    def test_access(self):
        url = reverse("sales:customer_logs")
        for role in (User.Roles.OWNER, User.Roles.CEO, User.Roles.ACCOUNTING, User.Roles.ADMIN):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(url).status_code, 200, role)
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_links(self):
        ana = Customer.objects.get(name="Ana Dizon")
        self.client.force_login(make_user(User.Roles.ACCOUNTING))
        log_url = reverse("sales:customer_log", args=[ana.pk])
        self.assertContains(self.client.get(reverse("accounting:report_customer_credit")), log_url)
        self.assertContains(self.client.get(reverse("dashboard:index")), reverse("sales:customer_logs"))
        self.client.force_login(make_user(User.Roles.ADMIN))
        self.assertContains(self.client.get(reverse("sales:customer_list")), log_url)
        self.assertContains(self.client.get(reverse("sales:customer_edit", args=[ana.pk])), log_url)

    def test_remove_and_backfill_skip(self):
        call_command("backfill_journal_entries", "--from", "2000-01-01", stdout=io.StringIO())
        self.assertFalse(JournalEntry.objects.filter(source_type__in=["SALE", "CREDIT_PAYMENT"]).exists())
        call_command("demo_customers", "--remove", stdout=io.StringIO())
        self.assertFalse(Customer.objects.exists())
        self.assertFalse(Sale.objects.exists())
        self.assertFalse(CreditPayment.objects.exists())
        self.assertFalse(CustomerLog.objects.exists())
        self.assertFalse(Product.objects.filter(sku="DEMO-SAMPLE-ITEM").exists())


class CreditHistoryModalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("demo_customers", stdout=io.StringIO())

    def test_store_credit_page_has_history_triggers(self):
        maria = Customer.objects.get(name="Maria Santos")
        ramon = Customer.objects.get(name="Ramon Cruz")  # owes nothing
        self.client.force_login(make_user(User.Roles.ADMIN))
        resp = self.client.get(reverse("sales:credit_list"))
        self.assertContains(resp, reverse("sales:credit_history", args=[maria.pk]), count=2)  # name + button
        self.assertContains(resp, 'id="creditHistoryModal"')
        self.assertContains(resp, f'data-pay-target="#creditPaymentModal{maria.pk}"')
        self.assertNotContains(resp, f'data-pay-target="#creditPaymentModal{ramon.pk}"')
        self.assertContains(resp, "credit_history.js")

    def test_history_fragment(self):
        maria = Customer.objects.get(name="Maria Santos")
        self.client.force_login(make_user(User.Roles.ADMIN))
        resp = self.client.get(reverse("sales:credit_history", args=[maria.pk]))
        self.assertEqual([p.amount for p in resp.context["payments"]], [D("500.00"), D("1000.00")])
        self.assertEqual(resp.context["paid"]["total"], D("1500.00"))
        self.assertEqual(resp.context["charged"]["total"], D("3050.00"))
        self.assertContains(resp, "GC-7781203")
        self.assertNotContains(resp, "<html")  # a fragment, not a full page

    def test_history_needs_credit_permission(self):
        maria = Customer.objects.get(name="Maria Santos")
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertEqual(self.client.get(reverse("sales:credit_history", args=[maria.pk])).status_code, 403)


class OwnerCustomerLinksTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("demo_customers", stdout=io.StringIO())

    def test_overdue_alert_opens_for_owner(self):
        from apps.notifications.models import Notification
        from apps.notifications.services import check_accounting_alerts

        owner = make_user(User.Roles.OWNER)
        check_accounting_alerts()
        alert = Notification.objects.filter(recipient=owner, title__startswith="Store credit overdue").first()
        self.assertIsNotNone(alert)
        self.assertTrue(alert.url.endswith("/logs/"))
        self.client.force_login(owner)
        resp = self.client.get(alert.url)
        self.assertContains(resp, "Unpaid charges")
        self.assertContains(resp, "Overdue")

    def test_old_edit_links_redirect_to_log(self):
        ana = Customer.objects.get(name="Ana Dizon")
        self.client.force_login(make_user(User.Roles.OWNER))
        resp = self.client.get(reverse("sales:customer_edit", args=[ana.pk]))
        self.assertRedirects(resp, reverse("sales:customer_log", args=[ana.pk]))
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertEqual(self.client.get(reverse("sales:customer_edit", args=[ana.pk])).status_code, 403)
