from decimal import Decimal

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accounts.permissions import Permission, user_can
from apps.inventory.tests.helpers import make_user
from apps.notifications.models import Notification
from apps.sales import credit_requests
from apps.sales.models import CreditLimitRequest, Customer, CustomerLog

D = Decimal


def customer(name="Nina Cruz", limit="0", **extra):
    fields = {"id_type": "PHILSYS", "id_number": f"ID-{name}", **extra}
    return Customer.objects.create(name=name, credit_limit=D(limit), **fields)


class CreditPermissionTests(TestCase):
    def test_only_owner_and_accounting_set_limits(self):
        for role in (User.Roles.OWNER, User.Roles.ACCOUNTING):
            self.assertTrue(user_can(make_user(role), Permission.CUSTOMERS_CREDIT), role)
        for role in (User.Roles.CASHIER, User.Roles.CEO, User.Roles.INVENTORY):
            self.assertFalse(user_can(make_user(role), Permission.CUSTOMERS_CREDIT), role)
        cashier = make_user(User.Roles.CASHIER)
        self.assertTrue(user_can(cashier, Permission.CREDIT_REQUEST))
        self.assertTrue(user_can(cashier, Permission.CUSTOMERS_MANAGE))

    def test_cashier_cannot_set_limit_on_customer_form(self):
        c = customer()
        self.client.force_login(make_user(User.Roles.CASHIER))
        page = self.client.get(reverse("sales:customer_edit", args=[c.pk]))
        self.assertNotContains(page, 'name="credit_limit"')
        self.assertContains(page, "Request credit limit")
        self.client.post(reverse("sales:customer_edit", args=[c.pk]), {
            "name": c.name, "id_type": "PHILSYS", "id_number": c.id_number, "credit_limit": "5000", "is_active": "on",
        })
        c.refresh_from_db()
        self.assertEqual(c.credit_limit, D("0"))
        self.assertEqual(self.client.post(reverse("sales:credit_limit_set", args=[c.pk]), {"amount": "5000"}).status_code, 403)


class CreditRequestFlowTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.owner = make_user(User.Roles.OWNER)
        self.accounting = make_user(User.Roles.ACCOUNTING)
        self.customer = customer(limit="1000")

    def ask(self, amount="3000", reason="Buys every week for his shop", user=None):
        self.client.force_login(user or self.cashier)
        return self.client.post(reverse("sales:credit_request_create", args=[self.customer.pk]),
                                {"amount": amount, "reason": reason})

    def test_cashier_request_notifies_approvers(self):
        self.ask()
        req = CreditLimitRequest.objects.get()
        self.assertEqual((req.status, req.current_limit, req.requested_limit), ("PENDING", D("1000"), D("3000")))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_limit, D("1000"))  # unchanged until approved
        self.assertEqual(self.customer.logs.get().action, CustomerLog.Action.CREDIT_REQUEST)
        notified = set(Notification.objects.values_list("recipient_id", flat=True))
        self.assertIn(self.owner.pk, notified)
        self.assertIn(self.accounting.pk, notified)
        self.assertNotIn(self.cashier.pk, notified)
        page = self.client.get(reverse("sales:customer_edit", args=[self.customer.pk]))
        self.assertContains(page, "Waiting for approval")
        self.assertNotContains(page, 'id="creditRequestModal"')

    def test_request_rules(self):
        self.ask(reason="")
        self.ask(amount="1000")
        self.assertFalse(CreditLimitRequest.objects.exists())
        no_id = customer("No Id", id_type="", id_number="")
        with self.assertRaisesMessage(credit_requests.CreditRequestError, "Add the customer's ID"):
            credit_requests.request_limit(customer=no_id, amount="500", reason="x", user=self.cashier)
        self.ask()
        self.ask(amount="4000")
        self.assertEqual(CreditLimitRequest.objects.count(), 1)  # one pending per customer

    def test_accounting_approves_other_amount(self):
        self.ask()
        req = CreditLimitRequest.objects.get()
        self.client.force_login(self.cashier)
        self.assertEqual(self.client.post(reverse("sales:credit_request_decide", args=[req.pk]), {"action": "approve"}).status_code, 403)
        self.client.force_login(self.accounting)
        self.client.post(reverse("sales:credit_request_decide", args=[req.pk]), {"action": "approve", "amount": "2500", "note": "Start lower"})
        req.refresh_from_db()
        self.customer.refresh_from_db()
        self.assertEqual((req.status, req.approved_limit, req.decided_by), ("APPROVED", D("2500.00"), self.accounting))
        self.assertEqual(self.customer.credit_limit, D("2500.00"))
        log = self.customer.logs.filter(action=CustomerLog.Action.CREDIT_LIMIT).get()
        self.assertIn("approved request from", log.description)
        self.assertIn("asked ₱3,000.00", log.description)
        # Deciding twice is refused.
        self.client.post(reverse("sales:credit_request_decide", args=[req.pk]), {"action": "reject", "note": "no"})
        req.refresh_from_db()
        self.assertEqual(req.status, "APPROVED")

    def test_owner_rejects_with_reason(self):
        self.ask()
        req = CreditLimitRequest.objects.get()
        self.client.force_login(self.owner)
        self.client.post(reverse("sales:credit_request_decide", args=[req.pk]), {"action": "reject", "note": ""})
        req.refresh_from_db()
        self.assertEqual(req.status, "PENDING")  # a reason is required
        self.client.post(reverse("sales:credit_request_decide", args=[req.pk]), {"action": "reject", "note": "Late payments"})
        req.refresh_from_db()
        self.customer.refresh_from_db()
        self.assertEqual((req.status, req.decision_note), ("REJECTED", "Late payments"))
        self.assertEqual(self.customer.credit_limit, D("1000"))
        self.client.force_login(self.cashier)
        self.assertContains(self.client.get(reverse("sales:customer_edit", args=[self.customer.pk])), "Late payments")

    def test_cancel_only_by_requester(self):
        self.ask()
        req = CreditLimitRequest.objects.get()
        self.client.force_login(make_user(User.Roles.CASHIER))
        self.client.post(reverse("sales:credit_request_cancel", args=[req.pk]))
        req.refresh_from_db()
        self.assertEqual(req.status, "PENDING")
        self.client.force_login(self.cashier)
        self.client.post(reverse("sales:credit_request_cancel", args=[req.pk]))
        req.refresh_from_db()
        self.assertEqual(req.status, "CANCELLED")

    def test_direct_set_limit(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("sales:credit_limit_set", args=[self.customer.pk]), {"amount": "400", "note": "Lowered"})
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_limit, D("400.00"))
        self.assertIn("set directly: Lowered", self.customer.logs.get().description)
        self.ask()
        self.client.force_login(self.owner)
        self.client.post(reverse("sales:credit_limit_set", args=[self.customer.pk]), {"amount": "900"})
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.credit_limit, D("400.00"))  # refused while a request waits

    def test_requests_page(self):
        other = make_user(User.Roles.CASHIER)
        self.ask()
        credit_requests.request_limit(customer=customer("Other"), amount="800", reason="r", user=other)
        self.client.force_login(self.accounting)
        page = self.client.get(reverse("sales:credit_requests"))
        self.assertEqual(len(page.context["page_obj"].object_list), 2)
        self.assertContains(page, 'id="approveModal')
        self.assertEqual(page.context["pending_credit_requests"].count, 2)  # sidebar badge
        self.assertContains(page, "bi-bell")  # Accounting has the bell
        self.client.force_login(self.cashier)
        page = self.client.get(reverse("sales:credit_requests"))
        self.assertEqual([r.customer.name for r in page.context["page_obj"]], ["Nina Cruz"])  # own only
        self.assertNotContains(page, 'id="approveModal')
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertEqual(self.client.get(reverse("sales:credit_requests")).status_code, 403)

    def test_customer_credit_report_buttons(self):
        self.ask()
        self.client.force_login(self.accounting)
        page = self.client.get(reverse("accounting:report_customer_credit"), {"show": "all"})
        self.assertContains(page, "₱3,000.00")  # pending request shown instead of the Set button
        self.assertContains(page, 'id="setLimitModal"')
        self.client.force_login(make_user(User.Roles.CEO))
        self.assertNotContains(self.client.get(reverse("accounting:report_customer_credit")), 'id="setLimitModal"')
