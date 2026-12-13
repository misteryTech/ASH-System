from django.test import TestCase
from django.urls import reverse

from apps.inventory.tests.helpers import make_product, make_user
from apps.notifications.models import Notification

from .models import RolePermission, User
from .permissions import DEFAULTS, EDITABLE_ROLES, Permission, role_permission_map, user_can

P = Permission
R = User.Roles


def form_data(pairs):
    return {f"{role}:{perm}": "on" for role, perm in pairs}


def current_pairs():
    return {(role, perm) for perm, roles in role_permission_map().items() for role in roles}


class RolePermissionDefaultsTests(TestCase):
    def test_seeded_defaults_match_previous_fixed_access(self):
        self.assertEqual(role_permission_map(), {p: set(roles) for p, roles in DEFAULTS.items()})

    def test_administrator_always_has_everything(self):
        RolePermission.objects.all().delete()
        admin = make_user(R.ADMIN)
        for perm in P.values:
            self.assertTrue(user_can(admin, perm))
        self.client.force_login(admin)
        self.assertEqual(self.client.get(reverse("inventory:cost_monitor")).status_code, 200)


class RolePermissionsPageTests(TestCase):
    def setUp(self):
        self.admin = make_user(R.ADMIN)
        self.other_admin = make_user(R.ADMIN)
        self.url = reverse("accounts:role_permissions")

    def test_only_administrators(self):
        for role in EDITABLE_ROLES:
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(self.url).status_code, 403, role)
            self.assertEqual(self.client.post(self.url, {}).status_code, 403, role)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url).status_code, 200)

    def test_page_shows_current_matrix(self):
        self.client.force_login(self.admin)
        resp = self.client.get(self.url)
        checked = {
            cell["name"]: cell["checked"] for row in resp.context["rows"] for cell in row["cells"]
        }
        self.assertTrue(checked["OWNER:cost_monitor_view"])
        self.assertFalse(checked["CASHIER:cost_monitor_view"])
        self.assertNotIn("ADMIN:cost_monitor_view", checked)
        self.assertContains(resp, 'name="OWNER:cost_monitor_view"')

    def test_granting_and_revoking_takes_effect_immediately(self):
        cashier, owner = make_user(R.CASHIER), make_user(R.OWNER)
        wanted = current_pairs() | {(R.CASHIER, P.COST_MONITOR_VIEW)}
        wanted -= {(R.OWNER, P.COST_MONITOR_VIEW)}

        self.client.force_login(self.admin)
        resp = self.client.post(self.url, form_data(wanted))
        self.assertRedirects(resp, self.url)
        self.assertEqual(current_pairs(), wanted)

        self.client.force_login(cashier)
        self.assertEqual(self.client.get(reverse("inventory:cost_monitor")).status_code, 200)
        self.assertContains(self.client.get(reverse("dashboard:index")), reverse("inventory:cost_monitor"))

        self.client.force_login(owner)
        self.assertEqual(self.client.get(reverse("inventory:cost_monitor")).status_code, 403)
        self.assertNotContains(self.client.get(reverse("inventory:product_list")), "<span>Cost Monitor</span>")

    def test_manage_inventory_includes_view_products(self):
        cashier = make_user(R.CASHIER)
        self.client.force_login(self.admin)
        self.client.post(self.url, form_data(current_pairs() | {(R.CASHIER, P.INVENTORY_MANAGE)}))
        self.assertTrue(user_can(cashier, P.PRODUCTS_VIEW))
        self.client.force_login(cashier)
        self.assertEqual(self.client.get(reverse("inventory:product_create")).status_code, 200)
        self.assertEqual(self.client.get(reverse("inventory:product_list")).status_code, 200)

    def test_revoking_manage_hides_edit_buttons(self):
        product = make_product()
        inventory = make_user(R.INVENTORY)
        self.client.force_login(self.admin)
        self.client.post(self.url, form_data(current_pairs() - {(R.INVENTORY, P.INVENTORY_MANAGE)}))
        self.client.force_login(inventory)
        detail = self.client.get(reverse("inventory:product_detail", args=[product.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertNotContains(detail, reverse("inventory:product_edit", args=[product.pk]))
        self.assertEqual(self.client.get(reverse("inventory:product_edit", args=[product.pk])).status_code, 403)

    def test_administrator_column_cannot_be_changed(self):
        self.client.force_login(self.admin)
        self.client.post(self.url, form_data(current_pairs() | {(R.ADMIN, P.COST_MONITOR_VIEW)}))
        self.assertFalse(RolePermission.objects.filter(role=R.ADMIN).exists())
        self.client.post(self.url, {})  # untick everything
        self.assertFalse(RolePermission.objects.exists())
        self.assertEqual(self.client.get(reverse("inventory:cost_monitor")).status_code, 200)

    def test_change_notifies_other_admins(self):
        self.client.force_login(self.admin)
        self.client.post(self.url, form_data(current_pairs() | {(R.CASHIER, P.PRODUCTS_VIEW)}))
        note = Notification.objects.get(recipient=self.other_admin)
        self.assertEqual(note.title, "Role permissions changed")
        self.assertIn("Granted — Cashier: View products.", note.message)
        self.assertFalse(Notification.objects.filter(recipient=self.admin).exists())

    def test_saving_without_changes_does_nothing(self):
        self.client.force_login(self.admin)
        resp = self.client.post(self.url, form_data(current_pairs()), follow=True)
        self.assertContains(resp, "No changes to save.")
        self.assertFalse(Notification.objects.exists())


class StaffDirectoryTests(TestCase):
    def setUp(self):
        self.admin = make_user(R.ADMIN, first_name="Reymark", last_name="Escalante")
        self.url = reverse("accounts:staff_directory")

    def test_only_administrators(self):
        for role in EDITABLE_ROLES:
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(self.url).status_code, 403, role)

    def test_lists_every_staff_member_grouped_by_role(self):
        make_user(R.CASHIER, first_name="Ana", last_name="Cruz")
        make_user(R.CASHIER, first_name="Ben", last_name="Reyes", is_active=False)
        make_user(R.CEO, first_name="Maria", last_name="Santos")
        self.client.force_login(self.admin)
        resp = self.client.get(self.url)

        self.assertContains(resp, "4 registered staff")
        self.assertContains(resp, "3 active")
        groups = {g["role"]: g for g in resp.context["groups"]}
        self.assertEqual([g["role"] for g in resp.context["groups"]], [value for value, _ in R.choices])
        self.assertEqual([u.get_full_name() for u in groups[R.CASHIER]["members"]], ["Ana Cruz", "Ben Reyes"])
        self.assertEqual(groups[R.CASHIER]["active_count"], 1)
        self.assertEqual(groups[R.OWNER]["members"], [])
        self.assertContains(resp, "No staff with this role yet.")
        self.assertEqual(groups[R.ADMIN]["access"], ["Full access to everything"])
        self.assertEqual(
            groups[R.CEO]["access"],
            ["View products", "Incoming stock", "Cost Monitor", "Activity logs", "Sales history", "View financial reports"],
        )
        for name in ("Reymark Escalante", "Ana Cruz", "Ben Reyes", "Maria Santos"):
            self.assertContains(resp, name)
