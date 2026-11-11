from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse

from apps.inventory.tests.helpers import make_user
from apps.notifications.models import Notification

from .models import PasswordResetRequest, User


class SingleSessionTests(TestCase):
    def test_older_session_is_signed_out_with_a_message(self):
        user = make_user(User.Roles.CASHIER)
        first = Client()
        first.force_login(user)
        first.get(reverse("dashboard:index"))
        # Another device now owns the account, but this session still exists.
        User.objects.filter(pk=user.pk).update(active_session_key="someone-elses-session")

        resp = first.get(reverse("dashboard:index"), follow=True)
        self.assertRedirects(resp, reverse("accounts:login"))
        self.assertContains(resp, "logged in on another device")



class PasswordResetRequestTests(TestCase):
    def setUp(self):
        cache.clear()  # rate-limit counters live in the cache
        self.admin = make_user(User.Roles.ADMIN)
        self.user = make_user(User.Roles.CASHIER)
        self.url = reverse("accounts:password_reset_request")

    def request_reset(self, identifier, message=""):
        return self.client.post(self.url, {"identifier": identifier, "message": message}, follow=True)

    def test_request_creates_record_and_notifies_admins(self):
        resp = self.request_reset(self.user.email.upper(), "Forgot it after leave")
        self.assertContains(resp, "Your request has been sent")
        req = PasswordResetRequest.objects.get()
        self.assertEqual((req.user, req.status, req.message), (self.user, "PENDING", "Forgot it after leave"))
        n = self.admin.notifications.get()
        self.assertEqual(n.title, f"Password reset requested: {self.user.username}")
        self.assertEqual(n.url, reverse("accounts:password_request_list"))

    def test_same_response_for_unknown_or_inactive_accounts(self):
        known = self.request_reset(self.user.username)
        unknown = self.request_reset("nobody-here")
        self.user.is_active = False
        self.user.save()
        inactive = self.request_reset(self.user.username)
        for resp in (known, unknown, inactive):
            self.assertContains(resp, "Your request has been sent")
        self.assertEqual(PasswordResetRequest.objects.count(), 1)

    def test_only_one_pending_request_per_user(self):
        self.request_reset(self.user.username)
        self.request_reset(self.user.username)
        self.assertEqual(PasswordResetRequest.objects.count(), 1)
        self.assertEqual(Notification.objects.count(), 1)

    def test_rate_limited_per_ip(self):
        for _ in range(5):
            self.request_reset("nobody")
        self.assertContains(self.request_reset(self.user.username), "Too many requests")
        self.assertFalse(PasswordResetRequest.objects.exists())

    def test_login_page_links_to_it(self):
        self.assertContains(self.client.get(reverse("accounts:login")), self.url)

    def test_full_flow_approve_login_forced_change(self):
        # The user is logged in somewhere when the reset is approved.
        old_device = Client()
        old_device.force_login(self.user)
        old_device.get(reverse("dashboard:index"))

        self.request_reset(self.user.username)
        req = PasswordResetRequest.objects.get()

        admin_client = Client()
        admin_client.force_login(self.admin)
        resp = admin_client.post(reverse("accounts:password_request_approve", args=[req.pk]), {"note": "Confirmed by phone"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Cache-Control"], "no-store")
        temp = resp.context["temporary_password"]
        self.assertContains(resp, temp)

        req.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual((req.status, req.handled_by, req.admin_note), ("APPROVED", self.admin, "Confirmed by phone"))
        self.assertTrue(self.user.must_change_password)
        self.assertTrue(self.user.check_password(temp))
        self.assertFalse(self.user.check_password("Test-pass-123!"))  # old password no longer works

        # The old session was ended.
        self.assertRedirects(old_device.get(reverse("dashboard:index")), f"{reverse('accounts:login')}?next=/dashboard/")

        # Log in with the temporary password → every page sends you to Change Password.
        new_device = Client()
        new_device.post(reverse("accounts:login"), {"username": self.user.username, "password": temp})
        self.assertRedirects(new_device.get(reverse("dashboard:index")), reverse("accounts:change_password"))
        self.assertRedirects(new_device.get(reverse("accounts:profile")), reverse("accounts:change_password"))
        self.assertContains(new_device.get(reverse("accounts:change_password")), "temporary password")

        resp = new_device.post(reverse("accounts:change_password"), {
            "old_password": temp, "new_password1": "Brand-new-pass-77", "new_password2": "Brand-new-pass-77",
        })
        self.assertRedirects(resp, reverse("dashboard:index"))
        self.user.refresh_from_db()
        self.assertFalse(self.user.must_change_password)
        self.assertEqual(new_device.get(reverse("dashboard:index")).status_code, 200)

        # Can't approve the same request twice.
        resp = admin_client.post(reverse("accounts:password_request_approve", args=[req.pk]), follow=True)
        self.assertContains(resp, "already been handled")

    def test_reject(self):
        self.request_reset(self.user.username)
        req = PasswordResetRequest.objects.get()
        self.client.force_login(self.admin)
        self.client.post(reverse("accounts:password_request_reject", args=[req.pk]), {"note": "Not verified"})
        req.refresh_from_db()
        self.user.refresh_from_db()
        self.assertEqual((req.status, req.admin_note), ("REJECTED", "Not verified"))
        self.assertTrue(self.user.check_password("Test-pass-123!"))
        self.assertFalse(self.user.must_change_password)

    def test_admin_list_and_permissions(self):
        self.request_reset(self.user.username)
        self.client.force_login(self.admin)
        resp = self.client.get(reverse("accounts:password_request_list"))
        self.assertContains(resp, self.user.username)
        self.assertEqual(resp.context["pending_password_requests"], 1)  # sidebar badge
        for role in (User.Roles.OWNER, User.Roles.INVENTORY, User.Roles.CASHIER, User.Roles.ACCOUNTING):
            with self.subTest(role=role):
                self.client.force_login(make_user(role))
                self.assertEqual(self.client.get(reverse("accounts:password_request_list")).status_code, 403)
