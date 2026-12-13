import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.forms import ProductForm, StockAddForm
from apps.inventory.models import InventoryActivityLog, StorageLocation
from apps.inventory.services import record_product_field_changes, snapshot_product_fields
from apps.inventory.stock_fifo import receive_stock

from .helpers import make_product, make_user

TODAY = datetime.date.today()


def make_location(name="Shelf A-1", area="Front Store", **extra):
    location = StorageLocation(name=name, area=area, **extra)
    location.full_clean()
    location.save()
    return location


class LocationModelTests(TestCase):
    def test_label_and_duplicates(self):
        shelf = make_location()
        self.assertEqual(str(shelf), "Front Store · Shelf A-1")
        self.assertEqual(str(make_location("Bin 4", "")), "Bin 4")
        with self.assertRaises(ValidationError):
            make_location("  shelf   a-1 ", "front store")  # same place, different spacing/case
        make_location("Shelf A-1", "Warehouse")  # same shelf name in another area is fine


class LocationPagesTests(TestCase):
    def setUp(self):
        self.manager = make_user(User.Roles.INVENTORY)
        self.client.force_login(self.manager)

    def test_add_edit_and_deactivate(self):
        url = reverse("inventory:location_list")
        resp = self.client.post(url, {"name": "Rack 3", "area": "Warehouse", "is_active": "on"})
        self.assertRedirects(resp, url)
        location = StorageLocation.objects.get()
        product = make_product(location=location)
        page = self.client.get(url)
        self.assertContains(page, "Rack 3")
        self.assertEqual(page.context["items"][0].product_count, 1)

        edit = reverse("inventory:location_edit", args=[location.pk])
        self.assertContains(self.client.get(edit), product.name)
        self.client.post(edit, {"name": "Rack 3B", "area": "Warehouse", "is_active": "on"})
        location.refresh_from_db()
        self.assertEqual(location.name, "Rack 3B")

        self.client.post(reverse("inventory:location_toggle", args=[location.pk]))
        location.refresh_from_db()
        self.assertFalse(location.is_active)

    def test_quick_add_returns_the_new_location(self):
        url = reverse("inventory:location_quick_add")
        resp = self.client.post(url, {"name": "Cabinet B", "area": "Stock Room"})
        self.assertEqual(resp.status_code, 201)
        location = StorageLocation.objects.get()
        self.assertEqual(resp.json(), {"id": location.pk, "label": "Stock Room · Cabinet B"})
        dup = self.client.post(url, {"name": "cabinet b", "area": "stock room"})
        self.assertEqual(dup.status_code, 400)
        self.assertIn("already exists", dup.json()["error"])
        self.assertEqual(self.client.post(url, {"name": ""}).status_code, 400)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_only_inventory_managers(self):
        for role in (User.Roles.CASHIER, User.Roles.OWNER, User.Roles.CEO):
            with self.subTest(role=role):
                self.client.force_login(make_user(role))
                self.assertEqual(self.client.get(reverse("inventory:location_list")).status_code, 403)
                self.assertEqual(
                    self.client.post(reverse("inventory:location_quick_add"), {"name": "X"}).status_code, 403
                )
        self.assertFalse(StorageLocation.objects.exists())


class ProductLocationTests(TestCase):
    def test_product_form_offers_active_locations_and_keeps_current(self):
        active = make_location("Shelf A-1")
        old = make_location("Old Shelf", is_active=False)
        self.assertEqual(list(ProductForm().fields["location"].queryset), [active])
        product = make_product(location=old)
        self.assertIn(old, ProductForm(instance=product).fields["location"].queryset)

    def test_location_change_is_logged(self):
        shelf = make_location()
        product = make_product()
        user = make_user()
        before = snapshot_product_fields(product)
        product.location = shelf
        product.save()
        record_product_field_changes(product, before, user)
        log = InventoryActivityLog.objects.get(field_name="location")
        self.assertEqual((log.previous_value, log.new_value), ("", "Front Store · Shelf A-1"))

    def test_product_page_and_list_show_location(self):
        shelf = make_location()
        product = make_product(location=shelf, name="Spark Plug")
        make_product(name="Wiper Blade")
        self.client.force_login(make_user())
        detail = self.client.get(reverse("inventory:product_detail", args=[product.pk]))
        self.assertContains(detail, "Front Store · Shelf A-1")
        self.assertContains(detail, 'id="locationQuickAddModal"')
        found = self.client.get(reverse("inventory:product_list"), {"q": "shelf a-1"})
        self.assertContains(found, "Spark Plug")
        self.assertNotContains(found, "Wiper Blade")

    def test_create_page_has_location_with_new_button(self):
        make_location()
        self.client.force_login(make_user())
        page = self.client.get(reverse("inventory:product_create"))
        self.assertContains(page, 'name="location"')
        self.assertContains(page, "data-location-add=")
        self.assertContains(page, "location_quick_add.js")


class ReceiveStockLocationTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.shelf = make_location()
        self.rack = make_location("Rack 3", "Warehouse")

    def test_form_defaults(self):
        product = make_product()
        form = StockAddForm(product=product)
        self.assertIsNone(form.initial["location"])
        self.assertTrue(form.initial["set_product_location"])  # no usual location yet
        product.location = self.shelf
        form = StockAddForm(product=product)
        self.assertEqual(form.initial["location"], self.shelf.pk)
        self.assertFalse(form.initial["set_product_location"])

    def test_batch_remembers_where_it_was_put(self):
        product = make_product(location=self.shelf)
        batch = receive_stock(product=product, quantity=5, unit_cost=Decimal("10"), date_received=TODAY,
                              user=self.user, location=self.rack)
        self.assertEqual(batch.location, self.rack)
        product.refresh_from_db()
        self.assertEqual(product.location, self.shelf)  # usual location unchanged
        log = InventoryActivityLog.objects.get(action=InventoryActivityLog.Action.STOCK_ADDED)
        self.assertIn("Location: Warehouse · Rack 3.", log.remarks)

    def test_receiving_can_set_the_usual_location(self):
        product = make_product()
        receive_stock(product=product, quantity=5, unit_cost=Decimal("10"), date_received=TODAY,
                      user=self.user, location=self.rack, set_product_location=True)
        product.refresh_from_db()
        self.assertEqual(product.location, self.rack)
        self.assertTrue(InventoryActivityLog.objects.filter(field_name="location", new_value="Warehouse · Rack 3").exists())

    def test_receive_stock_page_posts_location(self):
        product = make_product()
        self.client.force_login(self.user)
        resp = self.client.post(reverse("inventory:product_add_stock", args=[product.pk]), {
            "quantity": "4", "unit_cost": "10.00", "date_received": TODAY.isoformat(),
            "location": self.shelf.pk, "set_product_location": "on",
        })
        self.assertEqual(resp.status_code, 302)
        product.refresh_from_db()
        self.assertEqual(product.location, self.shelf)
        self.assertEqual(product.batches.get().location, self.shelf)
        detail = self.client.get(reverse("inventory:product_detail", args=[product.pk]))
        self.assertContains(detail, "Put away at (location)")


class PosLocationTests(TestCase):
    def test_pos_does_not_show_locations(self):
        from apps.sales.tests import stocked_product

        product = stocked_product(qty=3, name="Oil Filter")
        product.location = make_location("Bin 7", "Stock Room")
        product.save()
        self.client.force_login(make_user(User.Roles.CASHIER))
        resp = self.client.get(reverse("sales:pos"))
        card = next(c for c in resp.context["products_data"] if c["name"] == "Oil Filter")
        self.assertNotIn("location", card)
        self.assertNotContains(resp, "Stock Room")


class FetchedFromTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.store = make_location("Front Shelf A", "Store")
        self.back = make_location("Rack 1", "Stock Room")

    def test_sale_logs_where_units_were_fetched(self):
        from apps.inventory.models import BatchConsumption
        from apps.inventory.stock_fifo import MovementType, consume_stock_fifo

        product = make_product()
        receive_stock(product=product, quantity=2, unit_cost=Decimal("10"), user=self.user,
                      date_received=TODAY - datetime.timedelta(days=5), location=self.back)
        receive_stock(product=product, quantity=5, unit_cost=Decimal("10"), user=self.user,
                      date_received=TODAY, location=self.store)
        consume_stock_fifo(product, 3, MovementType.SALE, reference="OR-TEST", user=self.user)

        rows = list(BatchConsumption.objects.order_by("id").values_list("location_name", "quantity"))
        self.assertEqual(rows, [("Stock Room · Rack 1", 2), ("Store · Front Shelf A", 1)])
        log = InventoryActivityLog.objects.get(action=InventoryActivityLog.Action.STOCK_DEDUCTED)
        self.assertIn("Fetched from: Stock Room · Rack 1 ×2, Store · Front Shelf A ×1.", log.remarks)

        self.client.force_login(make_user(User.Roles.OWNER))
        found = self.client.get(reverse("inventory:activity_log_list"), {"q": "stock room"})
        self.assertIn(log, list(found.context["page_obj"]))
        batch = product.batches.get(location=self.back)
        page = self.client.get(reverse("inventory:stock_batch_detail", args=[batch.pk]))
        self.assertContains(page, "Fetched From")

    def test_unplaced_stock_says_so(self):
        from apps.inventory.stock_fifo import MovementType, consume_stock_fifo

        product = make_product()
        receive_stock(product=product, quantity=2, unit_cost=Decimal("10"), date_received=TODAY, user=self.user)
        consume_stock_fifo(product, 1, MovementType.SALE, user=self.user)
        log = InventoryActivityLog.objects.get(action=InventoryActivityLog.Action.STOCK_DEDUCTED)
        self.assertIn("Fetched from: location not set ×1.", log.remarks)


class SeedDemoLocationsTests(TestCase):
    def test_places_demo_stock_in_store_and_stock_room(self):
        from io import StringIO

        from django.core.management import call_command

        from apps.inventory.models import Product, StockBatch

        make_user(User.Roles.ADMIN)
        call_command("seed_demo_products", stdout=StringIO())
        call_command("seed_demo_locations", stdout=StringIO())
        self.assertEqual(set(StorageLocation.objects.values_list("area", flat=True)), {"Store", "Stock Room"})
        demo = Product.objects.filter(sku__startswith="DEMO-")
        self.assertFalse(demo.filter(location__isnull=True).exists())
        self.assertTrue(all(p.location.area == "Store" for p in demo))
        two = Product.objects.get(sku="DEMO-BRK-001")  # two deliveries
        areas = [b.location.area for b in two.batches.order_by("date_received")]
        self.assertEqual(areas, ["Stock Room", "Store"])
        self.assertTrue(StockBatch.objects.filter(location__area="Stock Room").exists())
        quantities = list(demo.values_list("quantity_on_hand", flat=True))

        out = StringIO()
        call_command("seed_demo_locations", stdout=out)  # again: nothing changes
        self.assertIn("0 product(s) and 0 batch(es) placed", out.getvalue())
        self.assertEqual(list(demo.values_list("quantity_on_hand", flat=True)), quantities)


class LocationsOverviewTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.shelf = make_location("Front Shelf A", "Store")
        self.rack = make_location("Rack 1", "Stock Room")
        self.product = make_product(name="Brake Pad")
        receive_stock(product=self.product, quantity=5, unit_cost=Decimal("10"), user=self.user,
                      date_received=TODAY - datetime.timedelta(days=3), location=self.rack)
        receive_stock(product=self.product, quantity=3, unit_cost=Decimal("10"), user=self.user,
                      date_received=TODAY, location=self.shelf)
        loose = make_product(name="Loose Bolt")
        receive_stock(product=loose, quantity=4, unit_cost=Decimal("2"), date_received=TODAY, user=self.user)

    def test_owner_sees_units_per_area_and_location(self):
        from apps.inventory.stock_fifo import MovementType, consume_stock_fifo

        consume_stock_fifo(self.product, 2, MovementType.SALE, reference="OR-1", user=self.user)
        self.client.force_login(make_user(User.Roles.OWNER))
        resp = self.client.get(reverse("inventory:locations_overview"))
        self.assertEqual(resp.status_code, 200)
        cards = {a["name"]: a for a in resp.context["area_cards"]}
        self.assertEqual(cards["Stock Room"]["units"], 3)
        self.assertEqual(cards["Store"]["units"], 3)
        self.assertEqual(cards["Not placed"]["units"], 4)
        self.assertEqual(cards["Store"]["value"], Decimal("30.00"))
        self.assertIsNone(resp.context["places"][-1]["id"])  # unplaced stock listed last
        self.assertEqual(resp.context["recent_fetches"][0].location_name, "Stock Room · Rack 1")
        self.assertContains(resp, "Stock by Location")
        self.assertContains(resp, "Value at cost")

    def test_filters(self):
        self.client.force_login(make_user(User.Roles.OWNER))
        store = self.client.get(reverse("inventory:locations_overview"), {"area": "Store"})
        self.assertEqual([p["name"] for p in store.context["places"]], ["Front Shelf A"])
        none = self.client.get(reverse("inventory:locations_overview"), {"area": "__none__"})
        self.assertEqual([p["products"][0]["name"] for p in none.context["places"]], ["Loose Bolt"])
        found = self.client.get(reverse("inventory:locations_overview"), {"q": "rack"})
        self.assertEqual([p["name"] for p in found.context["places"]], ["Rack 1"])

    def test_access(self):
        url = reverse("inventory:locations_overview")
        for role in (User.Roles.OWNER, User.Roles.CEO, User.Roles.INVENTORY):
            self.client.force_login(make_user(role))
            self.assertEqual(self.client.get(url).status_code, 200, role)
        self.client.force_login(make_user(User.Roles.CASHIER))
        self.assertEqual(self.client.get(url).status_code, 403)
        # Inventory staff have no cost view by default: no money shown
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertNotContains(self.client.get(url), "Value at cost")
        self.client.force_login(make_user(User.Roles.OWNER))
        self.assertContains(self.client.get(reverse("dashboard:index")), url)
