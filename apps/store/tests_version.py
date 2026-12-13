from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.tests.helpers import make_user
from config.version import RELEASES, VERSION


class VersionTests(TestCase):
    def test_current_version_is_first_release(self):
        self.assertEqual(VERSION, RELEASES[0]["version"])
        self.assertEqual(len({r["version"] for r in RELEASES}), len(RELEASES))

    def test_admin_sees_version_page_and_footer(self):
        self.client.force_login(make_user(User.Roles.ADMIN))
        resp = self.client.get(reverse("store:version"))
        self.assertContains(resp, f"Version {VERSION}")
        self.assertContains(resp, "System Version")  # sidebar link
        self.assertEqual(resp.context["system_version"], VERSION)

    def test_other_roles_do_not(self):
        for role in (User.Roles.OWNER, User.Roles.CEO, User.Roles.CASHIER, User.Roles.INVENTORY, User.Roles.ACCOUNTING):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(reverse("store:version")).status_code, 403)
            resp = self.client.get(reverse("dashboard:index"), follow=True)
            self.assertEqual(resp.status_code, 200)
            self.assertNotIn("system_version", resp.context)
            self.assertNotContains(resp, f"Version {VERSION}")
