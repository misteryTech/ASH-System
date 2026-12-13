from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.tests.helpers import make_user

PHONE = {"REMOTE_ADDR": "192.168.1.50"}


class OtherDeviceAccessTests(TestCase):
    def test_other_devices_get_only_public_pages(self):
        for url in ("/", reverse("shop:queue_display"), reverse("shop:queue_state")):
            self.assertEqual(self.client.get(url, **PHONE).status_code, 200, url)
        resp = self.client.get("/", **PHONE)
        self.assertNotContains(resp, reverse("accounts:login"))  # the logo is not a login link there
        for url in (reverse("accounts:login"), reverse("dashboard:index"), reverse("sales:pos"),
                    reverse("sales:counter_orders"), "/admin/", "/media/customers/ids/2026/id.png"):
            resp = self.client.get(url, **PHONE)
            self.assertEqual(resp.status_code, 404, url)
            self.assertContains(resp, "Page not available on this device", status_code=404)

    def test_logged_in_staff_on_other_device_still_blocked(self):
        self.client.force_login(make_user(User.Roles.ADMIN))
        self.assertEqual(self.client.get(reverse("dashboard:index"), **PHONE).status_code, 404)

    def test_this_computer_has_everything(self):
        self.assertEqual(self.client.get(reverse("accounts:login")).status_code, 200)
        self.assertContains(self.client.get("/"), reverse("accounts:login"))
        self.assertEqual(self.client.get(reverse("accounts:login"), REMOTE_ADDR="::1").status_code, 200)

    @override_settings(STAFF_DEVICE_IPS=["192.168.1.21", "10.0.0.0/24", "not-an-ip"])
    def test_listed_staff_devices(self):
        self.assertEqual(self.client.get(reverse("accounts:login"), REMOTE_ADDR="192.168.1.21").status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:login"), REMOTE_ADDR="10.0.0.77").status_code, 200)
        self.assertEqual(self.client.get(reverse("accounts:login"), REMOTE_ADDR="192.168.1.22").status_code, 404)

    def test_customer_can_order_from_phone(self):
        from apps.sales.models import CounterOrder
        from apps.sales.tests import stocked_product

        pad = stocked_product(qty=3, name="Brake Pad")
        resp = self.client.post(reverse("shop:place_order"), {"cart": f'[{{"id": {pad.pk}, "qty": 1}}]'}, **PHONE)
        order = CounterOrder.objects.get()
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.client.get(reverse("shop:order", args=[order.token]), **PHONE).status_code, 200)
        self.assertEqual(self.client.get(reverse("shop:order_status", args=[order.token]), **PHONE).status_code, 200)
