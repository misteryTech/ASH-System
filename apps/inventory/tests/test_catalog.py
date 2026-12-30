from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.models import ProductCompatibility, ProductImage, ProductVariationGroup, VariationGroupImage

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

    def test_variations_share_one_card(self):
        group = ProductVariationGroup.objects.create(name="Spark Plug")

        def variation(name, **extra):
            return make_product(name=f"Spark Plug - {name}", variation_name=name, variation_group=group, **extra)

        japan = variation("Japan", selling_price=150, quantity_on_hand=5, reorder_level=1)
        thailand = variation("Thailand", selling_price=110, discounted_price=100, reorder_level=1)
        variation("Hidden", is_active=False)
        make_product(name="Air Filter", quantity_on_hand=3)
        resp = self.client.get(URL)
        single, card = resp.context["page_obj"]
        self.assertEqual((single.card_name, card.card_name), ("Air Filter", "Spark Plug"))
        self.assertEqual(card.variations, [japan, thailand])
        self.assertEqual((card.price_from, card.price_to, card.stock_total, card.low_count), (100, 150, 5, 1))
        self.assertContains(resp, "2 products.")
        self.assertContains(resp, 'data-name="Spark Plug"')
        self.assertContains(resp, f'data-catalog-panel="{thailand.pk}"')
        self.assertNotContains(resp, "Hidden")
        # A search or filter that finds one variation points it out, with the others still there.
        for params in ({"q": thailand.sku}, {"stock": "out"}):
            card, = self.client.get(URL, params).context["page_obj"]
            self.assertEqual((card, len(card.variations)), (thailand, 2))
            self.assertEqual([getattr(v, "found", False) for v in card.variations], [False, True])

    def test_opens_on_main_product_images(self):
        group = ProductVariationGroup.objects.create(name="Spark Plug")
        japan, thailand = (
            make_product(name=f"Spark Plug - {name}", variation_name=name, variation_group=group, description="Iridium tip")
            for name in ("Japan", "Thailand")
        )
        ProductImage.objects.create(product=thailand, image="products/thailand.png", is_primary=True)

        def card():
            resp = self.client.get(URL)
            html = resp.content.decode()
            self.assertLess(html.index('data-catalog-panel="main"'), html.index(f'data-catalog-panel="{japan.pk}"'))
            return resp.context["page_obj"][0]

        # Without images of its own, the main product shows the variations' photos.
        self.assertEqual([p.image.name for p in card().main_pictures], ["products/thailand.png"])
        VariationGroupImage.objects.create(group=group, image="products/extra.png", sort_order=1)
        VariationGroupImage.objects.create(group=group, image="products/main.png", is_primary=True)
        shown = card()
        self.assertEqual([p.image.name for p in shown.main_pictures], ["products/main.png", "products/extra.png"])
        self.assertEqual(shown.main_description, "Iridium tip")
        self.assertNotIn("SKU", dict(shown.main_details))

    def test_pages_count_cards_not_variations(self):
        for n in range(24):
            group = ProductVariationGroup.objects.create(name=f"Item {n:02d}")
            for name in ("A", "B"):
                make_product(name=f"Item {n:02d} - {name}", variation_name=name, variation_group=group)
        with self.assertNumQueries(self._queries()):
            page = self.client.get(URL).context["page_obj"]
        self.assertEqual((len(page), page.paginator.num_pages), (24, 1))

    def _queries(self):
        """Queries for the same page showing a single item."""
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.client.get(URL)
        with CaptureQueriesContext(connection) as queries:
            self.client.get(URL, {"q": "Item 00"})
        return len(queries)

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
