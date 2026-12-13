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



class LoginRedirectTests(TestCase):
    def setUp(self):
        self.user = make_user(User.Roles.CASHIER)

    def login(self, next_url):
        return self.client.post(
            f"{reverse('accounts:login')}?next={next_url}",
            {"username": self.user.username, "password": "Test-pass-123!"},
        )

    def test_next_to_outside_site_is_ignored(self):
        for next_url in ("https://evil.example.com/", "//evil.example.com/"):
            self.client.logout()
            resp = self.login(next_url)
            self.assertRedirects(resp, reverse("dashboard:index"), fetch_redirect_response=False)

    def test_next_within_site_is_followed(self):
        resp = self.login(reverse("accounts:profile"))
        self.assertRedirects(resp, reverse("accounts:profile"), fetch_redirect_response=False)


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


class CeoRoleTests(TestCase):
    """CEO: its own role, with the same read-only business access as Owner."""

    def setUp(self):
        from apps.inventory.tests.helpers import make_product

        self.ceo = make_user(User.Roles.CEO)
        self.product = make_product()
        self.client.force_login(self.ceo)

    def test_ceo_is_a_separate_role(self):
        self.assertTrue(self.ceo.is_ceo)
        self.assertFalse(self.ceo.is_owner)
        self.assertFalse(self.ceo.is_administrator)
        self.assertTrue(self.ceo.is_business_viewer)
        self.assertEqual(self.ceo.get_role_display(), "CEO")

    def test_ceo_can_view_business_reports(self):
        for url in (
            reverse("dashboard:index"),
            reverse("inventory:product_list"),
            reverse("inventory:product_detail", args=[self.product.pk]),
            reverse("inventory:stock_incoming_list"),
            reverse("inventory:cost_monitor"),
            reverse("inventory:activity_log_list"),
        ):
            self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_dashboard_shows_business_overview(self):
        resp = self.client.get(reverse("dashboard:index"))
        self.assertTemplateUsed(resp, "dashboard/owner_dashboard.html")
        self.assertIn("inventory_value", resp.context)
        self.assertContains(resp, "Business Overview")

    def test_ceo_cannot_manage_anything(self):
        for url in (
            reverse("inventory:product_create"),
            reverse("inventory:product_edit", args=[self.product.pk]),
            reverse("inventory:category_list"),
            reverse("inventory:supplier_list"),
            reverse("accounts:user_list"),
            reverse("accounts:password_request_list"),
            reverse("store:settings"),
            reverse("notifications:list"),
        ):
            self.assertEqual(self.client.get(url).status_code, 403, url)
        resp = self.client.post(
            reverse("inventory:product_add_stock", args=[self.product.pk]),
            {"quantity": 5, "unit_cost": "10.00", "date_received": "2026-01-01"},
        )
        self.assertEqual(resp.status_code, 403)

    def test_admin_can_create_a_ceo_and_dashboard_counts_them(self):
        admin = make_user(User.Roles.ADMIN)
        self.client.force_login(admin)
        resp = self.client.post(reverse("accounts:user_create"), {
            "first_name": "Maria", "last_name": "Santos", "username": "mceo",
            "email": "mceo@example.com", "role": User.Roles.CEO,
            "password1": "Strong-pass-981!", "password2": "Strong-pass-981!",
        })
        self.assertRedirects(resp, reverse("accounts:user_list"), fetch_redirect_response=False)
        self.assertEqual(User.objects.get(username="mceo").role, User.Roles.CEO)
        self.assertEqual(self.client.get(reverse("dashboard:index")).context["total_ceos"], 2)


class MessageModalTests(TestCase):
    """Alerts are shown in Bootstrap modals, not alert bars or browser dialogs."""

    def test_messages_render_in_modal_on_app_pages(self):
        admin = make_user(User.Roles.ADMIN)
        self.client.force_login(admin)
        resp = self.client.post(reverse("accounts:user_create"), {
            "first_name": "Ana", "last_name": "Cruz", "username": "ana", "email": "ana@example.com",
            "role": User.Roles.CASHIER, "password1": "Strong-pass-981!", "password2": "Strong-pass-981!",
        }, follow=True)
        self.assertContains(resp, 'id="messageModal"')
        self.assertContains(resp, 'data-message-level="success"')
        self.assertContains(resp, "User &#x27;ana&#x27; created successfully.")
        self.assertNotContains(resp, "alert-dismissible")
        self.assertContains(resp, "assets/js/modals.js")

    def test_messages_render_in_modal_on_login_page(self):
        resp = self.client.post(reverse("accounts:login"), {"username": "nobody", "password": "wrong"})
        self.assertContains(resp, 'id="messageModal"')
        self.assertContains(resp, 'data-message-level="danger"')
        self.assertContains(resp, "assets/js/modals.js")

    def test_no_modal_markup_without_messages(self):
        resp = self.client.get(reverse("accounts:login"))
        self.assertNotContains(resp, 'id="messageModal"')
        self.assertContains(resp, 'id="appDialog"')

    def test_no_browser_confirm_dialogs_left(self):
        from pathlib import Path

        from django.conf import settings

        roots = [settings.BASE_DIR / "templates", settings.BASE_DIR / "static" / "assets" / "js"]
        for root in roots:
            for path in Path(root).rglob("*"):
                if path.suffix in {".html", ".js"}:
                    text = path.read_text(encoding="utf-8")
                    self.assertNotRegex(text, r"(?<![\w.])confirm\(", path)
                    self.assertNotRegex(text, r"(?<![\w.])alert\(", path)
