from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.models import Brand, Category, Manufacturer, Supplier

from .helpers import make_product, make_user

LOOKUPS = {"category": Category, "brand": Brand, "manufacturer": Manufacturer, "supplier": Supplier}


class LookupListPageTests(TestCase):
    def test_added_from_the_list_page_window_is_active(self):
        self.client.force_login(make_user())
        for kind, model in LOOKUPS.items():
            with self.subTest(kind=kind):
                url = reverse(f"inventory:{kind}_list")
                self.assertContains(self.client.get(url), '<input type="hidden" name="is_active" value="on">', html=True)
                self.client.post(url, {"name": "Yamaha", "is_active": "on"})
                self.assertTrue(model.objects.get(name="Yamaha").is_active)


class LookupQuickAddTests(TestCase):
    def setUp(self):
        self.client.force_login(make_user())

    def url(self, kind):
        return reverse("inventory:lookup_quick_add", args=[kind])

    def test_adds_an_active_record(self):
        for kind, model in LOOKUPS.items():
            with self.subTest(kind=kind):
                resp = self.client.post(self.url(kind), {"name": "Yamaha"})
                self.assertEqual(resp.status_code, 201)
                obj = model.objects.get(name="Yamaha")
                self.assertTrue(obj.is_active)
                self.assertEqual(resp.json(), {"id": obj.pk, "label": "Yamaha"})
                dup = self.client.post(self.url(kind), {"name": "yamaha"})
                self.assertEqual(dup.status_code, 400)
                self.assertIn("already exists", dup.json()["error"])
                self.assertEqual(self.client.post(self.url(kind), {"name": ""}).status_code, 400)
                self.assertEqual(self.client.get(self.url(kind)).status_code, 405)
        self.assertEqual(self.client.post(self.url("product"), {"name": "X"}).status_code, 404)

    def test_other_fields_are_saved(self):
        parent = self.client.post(self.url("category"), {"name": "Engine"}).json()["id"]
        child = self.client.post(self.url("category"), {"name": "Pistons", "parent": parent})
        self.assertEqual(child.json()["label"], "Engine / Pistons")
        self.client.post(self.url("manufacturer"), {"name": "NGK", "country": "Japan"})
        self.assertEqual(Manufacturer.objects.get().country, "Japan")
        bad = self.client.post(self.url("supplier"), {"name": "Acme", "email": "nope"})
        self.assertEqual(bad.status_code, 400)
        self.assertFalse(Supplier.objects.exists())

    def test_inactive_duplicate_is_explained(self):
        Brand.objects.create(name="Bosch", normalized_name="bosch", is_active=False)
        resp = self.client.post(self.url("brand"), {"name": "Bosch"})
        self.assertIn("inactive", resp.json()["error"])

    def test_only_inventory_managers(self):
        self.client.force_login(make_user(User.Roles.CASHIER))
        self.assertEqual(self.client.post(self.url("brand"), {"name": "X"}).status_code, 403)
        self.assertFalse(Brand.objects.exists())

    def test_pages_have_the_buttons_and_windows(self):
        product = make_product()
        pages = {
            reverse("inventory:product_create"): ["category", "brand", "manufacturer"],
            reverse("inventory:product_edit", args=[product.pk]): ["category", "brand", "manufacturer"],
            reverse("inventory:product_detail", args=[product.pk]): ["supplier"],
        }
        for url, kinds in pages.items():
            page = self.client.get(url)
            for kind in kinds:
                with self.subTest(url=url, kind=kind):
                    self.assertContains(page, f'data-lookup-add="{kind}" data-lookup-target="id_{kind}"')
                    self.assertContains(page, f'id="quickAdd-{kind}"')
