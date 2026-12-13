from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.tests.helpers import make_user

from . import shortcuts
from .models import StoreSettings


def form_data(**keys):
    """A full Store Settings post with the given shortcut keys (others default)."""
    data = {"merchant_name": "ASH Auto Parts", "max_manual_discount_percent": "20"}
    for action, key in {**shortcuts.DEFAULTS, **keys}.items():
        data[f"shortcut_{action}"] = key
    return data


class ShortcutSettingsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = make_user(User.Roles.ADMIN)
        self.url = reverse("store:settings")

    def test_defaults_before_anything_is_saved(self):
        self.assertEqual(shortcuts.resolve({}), shortcuts.DEFAULTS)
        self.client.force_login(self.admin)
        resp = self.client.get(self.url)
        self.assertContains(resp, "POS Keyboard Shortcuts")
        self.assertContains(resp, '<option value="F9" selected>F9</option>', html=False)

    def test_admin_changes_and_switches_off_keys(self):
        self.client.force_login(self.admin)
        resp = self.client.post(self.url, form_data(complete_sale="F10", pay_card="Alt+3", clear_cart=""))
        self.assertRedirects(resp, self.url)
        keys = shortcuts.resolve(StoreSettings.load().pos_shortcuts)
        self.assertEqual((keys["complete_sale"], keys["pay_card"], keys["clear_cart"]), ("F10", "Alt+3", ""))

    def test_same_key_twice_is_refused(self):
        self.client.force_login(self.admin)
        resp = self.client.post(self.url, form_data(discount="F9"))  # F9 is Complete sale by default
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "F9 is already used")
        self.assertEqual(StoreSettings.load().pos_shortcuts, {})

    def test_browser_keys_and_junk_are_not_allowed(self):
        self.client.force_login(self.admin)
        for bad in ("F5", "F11", "F12", "Ctrl+P", "x"):
            with self.subTest(bad):
                resp = self.client.post(self.url, form_data(search=bad))
                self.assertEqual(resp.status_code, 200)
        self.assertEqual(shortcuts.resolve({"search": "F12"})["search"], "")

    def test_post_without_shortcut_fields_keeps_them(self):
        StoreSettings.objects.create(pk=1, pos_shortcuts={**shortcuts.DEFAULTS, "search": "Alt+1"})
        self.client.force_login(self.admin)
        self.client.post(self.url, {"merchant_name": "New Name", "max_manual_discount_percent": "20"})
        self.assertEqual(shortcuts.resolve(StoreSettings.load().pos_shortcuts)["search"], "Alt+1")

    def test_only_administrators_can_set_them(self):
        for role in (User.Roles.CASHIER, User.Roles.OWNER, User.Roles.CEO, User.Roles.INVENTORY):
            with self.subTest(role=role):
                self.client.force_login(make_user(role))
                self.assertEqual(self.client.post(self.url, form_data(search="F1", clear_cart="")).status_code, 403)
        self.assertEqual(StoreSettings.objects.filter(pos_shortcuts__has_key="search").count(), 0)


class PosShortcutTests(TestCase):
    def test_cashier_pos_receives_the_admin_keys(self):
        StoreSettings.objects.create(pk=1, pos_shortcuts={**shortcuts.DEFAULTS, "complete_sale": "Alt+9", "clear_cart": ""})
        self.client.force_login(make_user(User.Roles.CASHIER))
        resp = self.client.get(reverse("sales:pos"))
        keys = resp.context["pos_settings"]["shortcuts"]
        self.assertEqual(keys["complete_sale"], "Alt+9")
        self.assertEqual(keys["search"], "F2")
        self.assertNotIn("clear_cart", keys)
        for action in ("search", "customer", "exact_cash", "pay_cash", "pay_ewallet", "pay_card", "complete_sale", "clear_cart"):
            self.assertContains(resp, f'data-shortcut="{action}"')
        self.assertContains(resp, 'data-bs-target="#posHelpModal"')

    def test_script_knows_every_action(self):
        script = (Path(settings.BASE_DIR) / "static/assets/js/pos.js").read_text(encoding="utf-8")
        for action, _, _ in shortcuts.ACTIONS:
            self.assertRegex(script, rf"\n    {action}(\(\)|:)", action)


class PosHelperTests(TestCase):
    def test_help_button_opens_grouped_shortcuts_and_tips(self):
        StoreSettings.objects.create(pk=1, pos_shortcuts={**shortcuts.DEFAULTS, "clear_cart": ""})
        self.client.force_login(make_user(User.Roles.CASHIER))
        resp = self.client.get(reverse("sales:pos"))
        self.assertContains(resp, 'data-bs-target="#posHelpModal"')
        self.assertContains(resp, 'id="posHelpModal"')
        self.assertContains(resp, "POS Helper")
        self.assertContains(resp, "Tips")
        self.assertNotContains(resp, "pos-shortcut-legend")  # no inline list any more
        groups = {g["title"]: [r["action"] for r in g["rows"]] for g in resp.context["shortcut_groups"]}
        self.assertEqual(groups["Find items"], ["search", "customer"])
        self.assertEqual(groups["Finish"], ["view_cart", "complete_sale"])  # Clear cart switched off
        self.assertContains(resp, '<kbd class="pos-kbd pos-kbd-lg">F9</kbd><span>Complete sale</span>', html=False)
        self.assertRegex(resp.content.decode(), r"assets/js/pos\.js\?v=\d+")

    def test_discount_key_hidden_without_discount_permission(self):
        from apps.accounts.models import RolePermission

        RolePermission.objects.filter(permission=RolePermission.Permission.POS_DISCOUNT).delete()
        self.client.force_login(make_user(User.Roles.CASHIER))
        groups = self.client.get(reverse("sales:pos")).context["shortcut_groups"]
        actions = [r["action"] for g in groups for r in g["rows"]]
        self.assertNotIn("discount", actions)
        self.assertIn("complete_sale", actions)

    def test_helper_still_shows_tips_when_every_shortcut_is_off(self):
        StoreSettings.objects.create(pk=1, pos_shortcuts={a: "" for a in shortcuts.DEFAULTS})
        self.client.force_login(make_user(User.Roles.CASHIER))
        resp = self.client.get(reverse("sales:pos"))
        self.assertContains(resp, 'id="posHelpModal"')
        self.assertContains(resp, "Keyboard shortcuts are switched off")
        self.assertEqual(resp.context["shortcut_groups"], [])

    def test_script_opens_helper_with_question_mark(self):
        script = (Path(settings.BASE_DIR) / "static/assets/js/pos.js").read_text(encoding="utf-8")
        self.assertIn('e.key === "?"', script)
        self.assertIn('el("posHelpModal")', script)
