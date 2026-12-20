from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.models import ProductCompatibility

from .helpers import make_product, make_user

URL = reverse("inventory:catalog")


class CatalogTests(TestCase):
    def setUp(self):
        self.client.force_login(make_user(User.Roles.OWNER))

    def test_only_owner_and_admin(self):
        for role, status in ((User.Roles.ADMIN, 200), (User.Roles.CASHIER, 403), (User.Roles.INVENTORY, 403)):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(URL).status_code, status, role)
        self.client.logout()
        self.assertEqual(self.client.get(URL).status_code, 302)

    def test_menu_link(self):
        self.assertContains(self.client.get(reverse("dashboard:index")), f'href="{URL}"')
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertNotContains(self.client.get(reverse("dashboard:index")), f'href="{URL}"')

    def test_prices_and_details(self):
        product = make_product(name="Wiper", cost_price="60.00", selling_price=100, discounted_price=80, color="Black", length="12.500")
        ProductCompatibility.objects.create(product=product, vehicle_brand="Toyota", vehicle_model="Vios", year_from=2013, year_to=2018)
        make_product(name="Old thing", is_active=False)
        resp = self.client.get(URL)
        for text in ("Wiper", "₱80.00", "₱100.00", "₱60.00", "₱20.00 (25.0%)", "Black", "12.5 mm", "Toyota Vios (2013–2018)"):
            self.assertContains(resp, text)
        self.assertNotContains(resp, "Old thing")

    def test_filters_and_pages(self):
        for n in range(25):
            make_product(name=f"Bolt {n:02d}", quantity_on_hand=10, reorder_level=2)
        make_product(name="Empty nut", reorder_level=2)
        make_product(name="Few nut", quantity_on_hand=1, reorder_level=2)

        def names(**params):
            return [p.name for p in self.client.get(URL, params).context["page_obj"]]

        self.assertEqual(names(stock="out"), ["Empty nut"])
        self.assertEqual(names(stock="low"), ["Few nut"])
        self.assertEqual(len(names(q="Bolt")), 24)
        self.assertEqual(names(q="Bolt", page=2), ["Bolt 24"])
        self.assertContains(self.client.get(URL, {"q": "Bolt"}), "?q=Bolt&amp;page=2")
        self.assertEqual(names(category="x", q="nothing"), [])
