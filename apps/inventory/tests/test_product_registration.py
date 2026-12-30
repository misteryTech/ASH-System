import io
import shutil
import tempfile
from decimal import Decimal
from importlib import import_module

from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image

from apps.inventory.models import (
    Brand, Category, Manufacturer, Product, ProductAttribute, ProductVariationGroup, StorageLocation,
    sorted_images,
)
from apps.inventory.services import reusable_variations, save_specifications

from .helpers import make_product, make_user

CREATE = reverse("inventory:product_create")
VARIATION_FIELDS = ("variation", "country_of_origin", "manufacturer", "unit_of_measurement", "sku", "barcode_number", "part_number", "cost_price", "selling_price",
                    "reorder_level", "location")


def rows(prefix, fields, values, total=None):
    data = {f"{prefix}-TOTAL_FORMS": total or len(values), f"{prefix}-INITIAL_FORMS": 0}
    for i, value in enumerate(values):
        data.update({f"{prefix}-{i}-{name}": value.get(name, "") for name in fields})
    return data


def specs(*pairs):
    return rows("spec", ("attribute", "value"), [{"attribute": a, "value": v} for a, v in pairs])


def variations(*values):
    return {"registration_type": "variations", **rows("var", VARIATION_FIELDS, values)}


def row(name, cost="10", price="20", **extra):
    return {"variation": name, "cost_price": cost, "selling_price": price, **extra}


def picture(name):
    buffer = io.BytesIO()
    Image.new("RGB", (5, 5)).save(buffer, "PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), "image/png")


class RegistrationTests(TestCase):
    def setUp(self):
        self.client.force_login(make_user())
        self.category = Category.objects.create(name="Spark Plugs", normalized_name="spark plugs")
        self.brand = Brand.objects.create(name="NGK", normalized_name="ngk")
        self.shared = {
            "name": "Spark Plug", "category": self.category.pk, "brand": self.brand.pk,
            "unit_of_measurement": "PCS", "reorder_level": 5, "is_active": "on", "country_of_origin": "Japan",
        }

    def specs_of(self, product):
        return dict(product.attribute_values.values_list("attribute__name", "value"))

    def test_page_has_no_physical_details(self):
        page = self.client.get(CREATE)
        self.assertNotContains(page, "Physical Details")
        self.assertNotContains(page, 'name="thickness"')
        self.assertContains(page, 'name="unit_of_measurement"')
        self.assertContains(page, "With Variations")

    def test_single_product_with_typed_specifications(self):
        data = {**self.shared, "cost_price": 10, "selling_price": 20,
                **specs(("Color", "Black"), ("", ""), ("voltage", "12 V"))}
        self.client.post(CREATE, data)
        product = Product.objects.get()
        self.assertEqual(product.name, "Spark Plug")
        self.assertIsNone(product.variation_group)
        self.assertEqual(self.specs_of(product), {"Color": "Black", "Voltage": "12"})  # unit V is shown after it
        self.assertTrue(ProductAttribute.objects.filter(name="Color").exists())

    def test_blank_sku_and_barcode_are_generated(self):
        self.client.post(CREATE, {**self.shared, "cost_price": 10, "selling_price": 20, **specs()})
        single = Product.objects.get()
        self.assertTrue(single.sku)
        self.assertEqual(single.barcode_number, single.sku)
        self.client.post(CREATE, {**self.shared, "name": "Cap", **specs(), **variations(row("Red"), row("Blue", sku="cap-b"))})
        red, blue = Product.objects.filter(name__startswith="Cap").order_by("pk")
        self.assertEqual((red.barcode_number, blue.barcode_number), (red.sku, "CAP-B"))
        self.assertEqual(len({single.sku, red.sku, blue.sku}), 3)
        # An older product without them gets them when it is edited.
        Product.objects.filter(pk=single.pk).update(barcode_number=None)
        url = reverse("inventory:product_edit", args=[single.pk])
        data = {**self.shared, "cost_price": 10, "selling_price": 20, **specs()}
        self.client.post(url, data)
        single.refresh_from_db()
        self.assertTrue(single.sku)
        self.assertEqual(single.barcode_number, single.sku)
        # A SKU that is already another product's SKU or barcode is refused.
        Product.objects.filter(pk=red.pk).update(barcode_number="480001")
        for taken in ("CAP-B", "480001"):
            page = self.client.post(url, {**data, "sku": taken})
            self.assertEqual((list(page.context["form"].errors), len(page.context["form"].errors["sku"])), (["sku"], 1))

    def test_incomplete_or_repeated_specification_is_rejected(self):
        base = {**self.shared, "cost_price": 10, "selling_price": 20}
        for bad in (specs(("Color", "")), specs(("", "Black")), specs(("Color", "Black"), ("color ", "Red"))):
            self.assertEqual(self.client.post(CREATE, {**base, **bad}).status_code, 200)
        self.assertFalse(Product.objects.exists())

    def test_single_product_still_needs_prices(self):
        page = self.client.post(CREATE, {**self.shared, "cost_price": "", "selling_price": "", **specs()})
        self.assertEqual(page.status_code, 200)
        self.assertFalse(Product.objects.exists())

    def test_variations_share_details_and_keep_their_own(self):
        shelf = StorageLocation.objects.create(name="Shelf A", normalized_name="|shelf a")
        self.client.post(CREATE, {
            **self.shared, **specs(("Material", "Iridium")),
            **variations(row("Japan", "100", "150", country_of_origin="Japan", unit_of_measurement="SET", reorder_level=3, location=shelf.pk), {}, row("Thailand", "70", "110", country_of_origin="Thailand", barcode_number="885123")),
        })
        first, second = Product.objects.order_by("pk")
        self.assertEqual((first.name, second.name), ("Spark Plug - Japan", "Spark Plug - Thailand"))
        self.assertEqual((first.country_of_origin, second.country_of_origin), ("Japan", "Thailand"))
        self.assertEqual((first.unit_of_measurement, second.unit_of_measurement), ("SET", "PCS"))
        self.assertEqual((first.selling_price, second.selling_price), (Decimal("150"), Decimal("110")))
        self.assertEqual(second.barcode_number, "885123")
        self.assertEqual((first.reorder_level, first.location), (3, shelf))
        self.assertEqual((second.reorder_level, second.location), (0, None))  # not the shared form's 5
        self.assertNotEqual(first.sku, second.sku)
        self.assertEqual(first.variation_group, second.variation_group)
        for product in (first, second):
            self.assertEqual((product.brand, product.category), (self.brand, self.category))
            self.assertEqual(self.specs_of(product), {"Material": "Iridium"})
        page = self.client.get(reverse("inventory:product_detail", args=[first.pk]))
        # The main product is the heading; only its variations are listed under it.
        self.assertContains(page, '<h4 class="mb-0 pd-title">Spark Plug</h4>', html=True)
        self.assertEqual(page.context["variations"], [first, second])
        self.assertContains(page, reverse("inventory:product_detail", args=[second.pk]))
        self.assertContains(page, f"?variation_of={first.pk}")

    def test_variations_can_be_reused_for_another_item(self):
        self.assertNotContains(self.client.get(CREATE), "copy-variations")
        self.client.post(CREATE, {
            **self.shared, **specs(), **variations(row("Japan"), row("Thailand", country_of_origin="Thailand"))
        })
        self.client.post(CREATE, {**self.shared, "name": "Cap", **specs(), **variations(row("Red"), row("Blue"))})
        cap, plug = reusable_variations()
        self.assertEqual((cap["name"], plug["name"]), ("Cap", "Spark Plug"))
        # Same country for all: that is the item's, not the variation's.
        self.assertEqual(cap["rows"], [
            {"variation": "Red", "country_of_origin": "", "manufacturer": ""},
            {"variation": "Blue", "country_of_origin": "", "manufacturer": ""}])
        self.assertEqual(plug["rows"], [
            {"variation": "Japan", "country_of_origin": "", "manufacturer": ""},
            {"variation": "Thailand", "country_of_origin": "Thailand", "manufacturer": ""}])
        page = self.client.get(CREATE)
        self.assertContains(page, "Spark Plug (Japan, Thailand)")
        self.assertContains(page, '<option value="Red">')
        # Adding to Cap itself offers only the other items.
        source = Product.objects.get(name="Cap - Red")
        page = self.client.get(f"{CREATE}?variation_of={source.pk}")
        self.assertNotContains(page, "Cap (Red, Blue)")
        self.assertContains(page, "Spark Plug (Japan, Thailand)")

    def test_product_list_shows_one_row_per_item(self):
        self.client.post(CREATE, {
            **self.shared, **specs(),
            **variations(row("Japan", price="150", barcode_number="JP1"), row("Thailand", price="110")),
        })
        single = make_product(name="Oil Filter")
        url = reverse("inventory:product_list")
        self.assertContains(self.client.get(url), "data-low-stock-prompt")  # once a day; it names each variation
        page = self.client.get(url)
        self.assertContains(page, "| 2 products")
        self.assertEqual([r["product"] for r in page.context["rows"] if not r["group"]], [single])
        group_row = next(r for r in page.context["rows"] if r["group"])
        self.assertEqual((group_row["price_from"], group_row["price_to"]), (Decimal("110"), Decimal("150")))
        self.assertContains(page, "2 variations</button>")
        self.assertContains(page, f'id="variations-{group_row["group"].pk}"')
        self.assertNotContains(page, "Spark Plug - Japan")  # the shared name is not repeated
        # Finding one variation shows its item, with the match marked.
        found = self.client.get(url, {"q": "JP1"}).context["rows"]
        self.assertEqual([[(v.variation_name, v.is_match) for v in r["variations"]] for r in found],
                         [[("Japan", True), ("Thailand", False)]])
        Product.objects.filter(variation_name="Japan").update(is_active=False)
        row_now = self.client.get(url, {"status": "inactive"}).context["rows"][0]
        self.assertEqual((row_now["inactive_count"], row_now["all_inactive"]), (1, False))

    def test_variations_window_has_the_product_information(self):
        self.client.post(CREATE, {
            **self.shared, "description": "Long-life plug", **specs(("Material", "Iridium"), ("Grade", "A")),
            **variations(row("Japan", part_number="P-1"), row("Thailand", country_of_origin="Thailand")),
        })
        thailand = Product.objects.get(variation_name="Thailand")
        save_specifications(thailand, [("Material", "Iridium"), ("Grade", "B")])
        page = self.client.get(reverse("inventory:product_list"))
        item = page.context["rows"][0]
        info = dict(item["information"])
        self.assertEqual((info["Category"], info["Brand"]), ("Spark Plugs", "NGK"))
        for each in ("Unit", "Country of origin", "Manufacturer"):  # listed with each variation
            self.assertNotIn(each, info)
        self.assertEqual((info["Material"], info["Description"]), ("Iridium", "Long-life plug"))
        self.assertNotIn("Grade", info)
        self.assertEqual([v.own_specs for v in item["variations"]], [[("Grade", "A")], [("Grade", "B")]])
        for text in ("Product Information", "Long-life plug", "Part no. P-1", "Reorder at 0"):
            self.assertContains(page, text)

    def test_product_list_query_count_does_not_grow(self):
        url = reverse("inventory:product_list")
        self.client.post(CREATE, {**self.shared, **specs(), **variations(row("A"), row("B"))})
        self.client.get(url)
        with CaptureQueriesContext(connection) as before:
            self.client.get(url)
        for name in ("X", "Y", "Z"):
            self.client.post(CREATE, {**self.shared, "name": name, **specs(), **variations(row("A"), row("B"))})
        self.client.get(url)
        with CaptureQueriesContext(connection) as after:
            self.client.get(url)
        self.assertEqual(len(before), len(after))

    def test_all_variations_or_none(self):
        make_product(sku="TAKEN")
        for bad in (
            [row("Red"), row("Blue", sku="taken")],  # SKU already used
            [row("Red", part_number="P1"), row("Blue", part_number="P1")],
            [row("Red"), row("red")],
            [row("Red"), row("Blue", price="")],
            [],
        ):
            with self.subTest(bad=bad):
                page = self.client.post(CREATE, {**self.shared, **specs(), **variations(*bad)})
                self.assertEqual(page.status_code, 200)
                self.assertContains(page, "field-error")
                self.assertEqual(Product.objects.count(), 1)
                self.assertFalse(ProductVariationGroup.objects.exists())

    def names_and_countries(self):
        return list(Product.objects.order_by("pk").values_list("name", "country_of_origin"))

    def test_same_variation_from_another_country_or_manufacturer(self):
        denso = Manufacturer.objects.create(name="Denso", normalized_name="denso")
        self.client.post(CREATE, {**self.shared, **specs(), **variations(
            row("Red", country_of_origin="Japan", part_number="P1"),
            row("Red", country_of_origin="Thailand", part_number="P1"),
            row("Blue", country_of_origin="Japan"),
            row("Green", country_of_origin="Japan"), row("Green", country_of_origin="Japan", manufacturer=denso.pk),
            row("", country_of_origin="China"), row("", manufacturer=denso.pk),
        )})
        self.assertEqual([p.variation_label for p in Product.objects.order_by("pk")], [
            "Red (Japan)", "Red (Thailand)", "Blue", "Green (Japan)", "Green (Japan, Denso)", "China", "Denso"])
        self.assertEqual(ProductVariationGroup.objects.count(), 1)

    def test_a_registered_product_is_not_registered_again(self):
        data = {**self.shared, **specs()}
        self.client.post(CREATE, {**data, **variations(row("Red", country_of_origin="Japan"))})
        again = {**data, "name": " spark  plug", **variations(row("Red", country_of_origin="Thailand"))}
        page = self.client.post(CREATE, {**again, "confirm_duplicate": "1"})
        self.assertContains(page, "already registered")
        self.assertEqual(Product.objects.count(), 1)
        # A single product with that name is stopped too.
        page = self.client.post(CREATE, {**data, "cost_price": 1, "selling_price": 2, "confirm_duplicate": "1"})
        first = Product.objects.get()
        self.assertContains(page, f"?variation_of={first.pk}")
        self.assertEqual(Product.objects.count(), 1)
        # The offered button adds the rows to the existing product.
        self.client.post(CREATE, {**again, "variation_of": first.pk})
        self.assertEqual(self.names_and_countries(), [
            ("Spark Plug - Red (Japan)", "Japan"), ("Spark Plug - Red (Thailand)", "Thailand")])
        self.assertEqual(ProductVariationGroup.objects.count(), 1)
        # The very same variation is refused.
        page = self.client.post(CREATE, {**again, "variation_of": first.pk})
        self.assertContains(page, "already registered with the same country")
        self.assertEqual(Product.objects.count(), 2)
        # Another brand is another product.
        other = Brand.objects.create(name="Bosch", normalized_name="bosch")
        self.client.post(CREATE, {**again, "brand": other.pk})
        self.assertEqual(ProductVariationGroup.objects.count(), 2)

    def test_edit_main_product_updates_all_variations(self):
        self.use_temporary_media()
        self.client.post(CREATE, {**self.shared, "short_description": "Old", **specs(), **variations(
            row("Red", price="150", part_number="P1"), row("Blue", price="110"))})
        red, blue = Product.objects.order_by("pk")
        url = reverse("inventory:main_product_edit", args=[blue.pk])
        for page in ("product_detail", "product_edit"):
            self.assertContains(self.client.get(reverse(f"inventory:{page}", args=[blue.pk])), url)
        page = self.client.get(url)
        self.assertEqual(page.context["form"]["short_description"].value(), "Old")
        data = {"name": "Spark Plug", "category": self.category.pk, "brand": self.brand.pk, "short_description": "New", "description": "Long text"}
        self.client.post(url, {**data, "name": "Glow Plug", "img-main_image": picture("m.png")})
        shown = list(Product.objects.order_by("pk").values_list("name", "short_description", "description", "selling_price"))
        self.assertEqual(shown, [("Glow Plug - Red", "New", "Long text", 150), ("Glow Plug - Blue", "New", "Long text", 110)])
        self.assertEqual(self.names(red.variation_group), ["m.png"])
        # A detail that differs is kept unless it is filled in.
        Product.objects.filter(pk=red.pk).update(description="Red only")
        page = self.client.get(url)
        self.assertContains(page, "Different per variation now")
        data["name"] = "Glow Plug"
        self.client.post(url, {**data, "short_description": "", "description": ""})
        self.assertEqual(list(Product.objects.order_by("pk").values_list("short_description", "description")),
                         [("", "Red only"), ("", "Long text")])
        self.client.post(url, {**data, "description": "Same"})
        self.assertEqual(set(Product.objects.values_list("description", flat=True)), {"Same"})

    def test_edit_main_product_refuses_duplicates(self):
        self.client.post(CREATE, {**self.shared, **specs(), **variations(row("Red", part_number="P1"), row("Blue"))})
        red, blue = Product.objects.order_by("pk")
        url = reverse("inventory:main_product_edit", args=[red.pk])
        single = make_product(name="Oil Filter", category=self.category, brand=self.brand)
        data = {"name": "Oil Filter", "category": self.category.pk, "brand": self.brand.pk, "description": "X"}
        self.assertContains(self.client.post(url, data), "already registered with this name")
        # The other brand already has this part number: nothing is saved.
        other = Brand.objects.create(name="Bosch", normalized_name="bosch")
        make_product(name="Else", brand=other, part_number="P1", country_of_origin=red.country_of_origin)
        page = self.client.post(url, {**data, "name": "Spark Plug", "brand": other.pk})
        self.assertContains(page, "Red: ")
        self.assertEqual(set(Product.objects.filter(variation_group=red.variation_group).values_list("brand", "description")), {(self.brand.pk, "")})
        # A single product has its own edit page; cashiers can't open this one.
        self.assertRedirects(self.client.get(reverse("inventory:main_product_edit", args=[single.pk])),
                             reverse("inventory:product_edit", args=[single.pk]))
        self.client.force_login(make_user("CASHIER"))
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_name_check_while_typing(self):
        url = reverse("inventory:product_name_check")

        def check(name, **params):
            return self.client.get(url, {"name": name, **params})

        self.client.post(CREATE, {**self.shared, **specs(), **variations(row("Red"), row("Blue"))})
        make_product(name="Oil Filter")
        make_product(name="Old Thing", is_active=False)
        self.assertContains(self.client.get(CREATE), url)
        same = {"category": self.category.pk, "brand": self.brand.pk}
        page = check(" spark  PLUG", **same)
        self.assertContains(page, "can't be registered again")
        self.assertContains(page, "data-add-to-existing")
        self.assertContains(page, "Already registered (2)")
        self.assertContains(page, 'data-variation="Red"')
        # Another brand, or nothing chosen yet: it may be the same product.
        for params in ({}, {"category": self.category.pk}, {"category": "x", "brand": "²"}):
            page = check("Spark Plug", **params)
            self.assertContains(page, "is already registered under")
            self.assertNotContains(page, "data-add-to-existing")
        self.assertContains(check("oil filter"), "Oil Filter")
        for name in ("", "  ", "Spark", "Spark Plug - Red", "Old Thing"):
            self.assertEqual(check(name, **same).content, b"", name)
        self.client.force_login(make_user("CASHIER"))
        self.assertEqual(check("Spark Plug").status_code, 403)

    def test_adding_shows_what_is_already_registered(self):
        self.assertNotContains(self.client.get(CREATE), "registered-variations")
        data = {**self.shared, **specs(), **variations(row("Red"), row("Blue"))}
        self.client.post(CREATE, data)
        red, blue = Product.objects.order_by("pk")
        Product.objects.filter(pk=red.pk).update(is_active=False)  # still registered
        make_product(name="Oil Filter")
        url = f"{CREATE}?variation_of={red.pk}"
        # Newest first: on opening, after a refused row, and when the name is typed again.
        for page in (self.client.get(url), self.client.post(CREATE, {**data, "variation_of": red.pk}), self.client.post(CREATE, data)):
            self.assertEqual(page.context["registered_variations"], [blue, red])
            self.assertContains(page, "Already registered (2)")
            self.assertContains(page, 'id="registered-variations"', count=1)
        single = Product.objects.get(name="Oil Filter")
        page = self.client.get(f"{CREATE}?variation_of={single.pk}")
        self.assertEqual(page.context["registered_variations"], [single])

    def test_single_product_becomes_a_variation(self):
        self.use_temporary_media()
        data = {**self.shared, **specs(("Color", "Red"))}
        self.client.post(CREATE, {
            **data, "cost_price": 10, "selling_price": 20, "img-main_image": picture("a.png"),
            "img-optional_1_image": picture("b.png")})
        single = Product.objects.get()
        Product.objects.filter(pk=single.pk).update(quantity_on_hand=7)
        page = self.client.get(f"{CREATE}?variation_of={single.pk}")
        self.assertContains(page, 'name="existing_variation"')
        self.assertContains(page, 'value="Japan"')  # suggested from its country
        rows_ = variations(row("", country_of_origin="Thailand"))
        self.assertContains(self.client.post(CREATE, {**data, **rows_}), "Add these variations to it")
        self.client.post(CREATE, {**data, **rows_, "variation_of": single.pk, "existing_variation": "Japan"})
        self.assertEqual(self.names_and_countries(), [
            ("Spark Plug - Japan", "Japan"), ("Spark Plug - Thailand", "Thailand")])
        single.refresh_from_db()
        self.assertEqual((single.quantity_on_hand, single.variation_name), (7, "Japan"))
        self.assertEqual(self.names(single.variation_group), ["a.png", "b.png"])
        self.assertEqual(self.names(single), [])

    def test_existing_single_product_needs_a_variation_name(self):
        single = make_product(name="Oil Filter")
        data = {**self.shared, "name": "Oil Filter", **specs(), **variations(row("Large")), "variation_of": single.pk}
        self.assertContains(self.client.post(CREATE, data), "what makes the existing one different")
        # A problem in a row leaves the single product as it was.
        self.client.post(CREATE, {**data, "existing_variation": "large"})
        single.refresh_from_db()
        self.assertEqual((single.name, single.variation_group), ("Oil Filter", None))

    def use_temporary_media(self):
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        override = override_settings(MEDIA_ROOT=media)
        override.enable()
        self.addCleanup(override.disable)

    def names(self, owner):
        """File names of the images of a product or variation group, main first."""
        return [image.image.name.rsplit("/", 1)[1] for image in sorted_images(type(owner).objects.get(pk=owner.pk))]

    def register_with_images(self):
        self.use_temporary_media()
        self.client.post(CREATE, {
            **self.shared, **specs(("Color", "Red")), **variations(row("Red"), row("Blue")),
            "img-main_image": picture("main.png"), "img-optional_1_image": picture("back.png"),
            "img-optional_2_image": picture("side.png"), "img-optional_3_image": picture("box.png"),
            "var-0-image": picture("red.png"),
        })
        red, blue = Product.objects.order_by("pk")
        return red, blue, red.variation_group

    def test_main_product_images_and_one_photo_per_variation(self):
        red, blue, group = self.register_with_images()
        self.assertEqual(self.names(group), ["main.png", "back.png", "side.png", "box.png"])
        self.assertEqual((self.names(red), self.names(blue)), (["red.png"], []))
        # Customers see the variation's photo first, then the main product's images.
        shown = [[i.image.name.rsplit("/", 1)[1] for i in p.all_pictures] for p in (red, blue)]
        self.assertEqual(shown, [["red.png", "main.png", "back.png", "side.png", "box.png"],
                                 ["main.png", "back.png", "side.png", "box.png"]])
        self.assertContains(self.client.get(reverse("inventory:product_list")), "/main.png")
        page = self.client.get(reverse("inventory:product_detail", args=[red.pk]))
        self.assertContains(page, "/box.png")
        self.assertContains(page, "/red.png")

    def test_add_variation_leaves_the_main_images(self):
        red, _, group = self.register_with_images()
        page = self.client.get(f"{CREATE}?variation_of={red.pk}")
        self.assertContains(page, 'value="Spark Plug"')
        self.assertContains(page, 'value="Color"')
        self.assertNotContains(page, 'name="img-main_image"')
        self.client.post(CREATE, {
            **self.shared, **specs(), **variations(row("Green")), "variation_of": red.pk,
            "var-0-image": picture("green.png")})
        self.assertEqual(group.products.count(), 3)
        self.assertEqual(self.names(group.products.get(variation_name="Green")), ["green.png"])
        self.assertEqual(len(self.names(group)), 4)

    def test_edit_main_images_and_the_variation_photo(self):
        red, blue, group = self.register_with_images()
        url = reverse("inventory:product_edit", args=[blue.pk])
        page = self.client.get(url)
        self.assertContains(page, 'name="photo-main_image"')
        self.assertNotContains(page, "photo-optional")
        self.client.post(url, {
            **self.shared, "variation_name": "Blue", "sku": blue.sku, "cost_price": 10, "selling_price": 20, **specs(),
            "img-main_image": picture("new.png"), "img-optional_3_remove": "on", "photo-main_image": picture("blue.png")})
        self.assertEqual(self.names(group), ["new.png", "back.png", "side.png"])
        self.assertEqual((self.names(red), self.names(blue)), (["red.png"], ["blue.png"]))

    def test_broken_variation_photo_is_rejected(self):
        bad = SimpleUploadedFile("x.png", b"not an image", "image/png")
        page = self.client.post(CREATE, {**self.shared, **specs(), **variations(row("A")), "var-0-image": bad})
        self.assertContains(page, "field-error")
        self.assertFalse(Product.objects.exists())

    def test_change_a_variations_photo(self):
        red, blue, group = self.register_with_images()
        change = lambda product: reverse("inventory:product_change_picture", args=[product.pk])
        self.assertTrue(self.client.post(change(red), {"image": picture("r2.png")}).json()["url"].endswith("/r2.png"))
        self.client.post(change(blue), {"image": picture("blue.png")})
        self.assertEqual((self.names(red), self.names(blue)), (["r2.png"], ["blue.png"]))
        self.assertEqual(len(self.names(group)), 4)
        # The upload box's address also keeps it to one photo.
        self.client.post(reverse("inventory:product_image_upload", args=[red.pk]), {"image": picture("r3.png")})
        self.assertEqual(self.names(red), ["r3.png"])
        bad = self.client.post(change(red), {"image": SimpleUploadedFile("x.gif", b"nope")})
        self.assertEqual((bad.status_code, bool(bad.json()["error"])), (400, True))
        self.client.force_login(make_user("CASHIER"))
        self.assertEqual(self.client.post(change(red), {"image": picture("z.png")}).status_code, 403)

    def test_database_update_sorts_out_old_images(self):
        """Before, shared images were copied onto every variation."""
        group = ProductVariationGroup.objects.create(name="Old")
        red, blue, plain = (make_product(variation_group=group, variation_name=n) for n in ("Red", "Blue", "Plain"))
        old = {red: ["red", "shared", "back"], blue: ["blue", "blue2", "shared"], plain: ["shared", "back"]}
        for product, files in old.items():
            for order, name in enumerate(files):
                product.images.create(image=f"products/{name}.png", is_primary=order == 0, sort_order=order)
        single = make_product()
        for order in range(2):
            single.images.create(image=f"products/s{order}.png", is_primary=order == 0, sort_order=order)
        import_module("apps.inventory.migrations.0015_main_product_images").move_images(apps, None)
        self.assertEqual(self.names(group), ["shared.png", "back.png", "blue2.png"])
        self.assertEqual([self.names(p) for p in (red, blue, plain)], [["red.png"], ["blue.png"], []])
        self.assertEqual(self.names(single), ["s0.png", "s1.png"])

    def test_edit_a_variation(self):
        self.client.post(CREATE, {**self.shared, **specs(), **variations(row("Japan"), row("Thailand"))})
        japan, thailand = Product.objects.order_by("pk")
        url = reverse("inventory:product_edit", args=[thailand.pk])
        page = self.client.get(url)
        self.assertEqual((page.context["form"]["name"].value(), page.context["form"]["variation_name"].value()),
                         ("Spark Plug", "Thailand"))
        self.assertContains(page, '<h4 class="mb-0">Spark Plug</h4>', html=True)
        self.assertContains(page, 'aria-current="true"', count=1)
        data = {**self.shared, "sku": thailand.sku, "cost_price": 10, "selling_price": 25, **specs()}

        def names():
            return list(Product.objects.order_by("pk").values_list("name", "variation_name"))

        for bad in ({"variation_name": "", "country_of_origin": ""}, {"variation_name": "japan", "country_of_origin": ""}, {"variation_name": "T", "name": "x" * 199}):
            self.assertContains(self.client.post(url, {**data, **bad}), "field-error")
        self.assertEqual(names(), [("Spark Plug - Japan", "Japan"), ("Spark Plug - Thailand", "Thailand")])
        # The same name is fine from another country, and both names then tell which is which.
        self.client.post(url, {**data, "variation_name": "Japan", "country_of_origin": "Vietnam"})
        self.assertEqual(names(), [("Spark Plug - Japan", "Japan"), ("Spark Plug - Japan (Vietnam)", "Japan")])
        # Only this variation changes...
        self.client.post(url, {**data, "variation_name": "Thai"})
        self.assertEqual(names(), [("Spark Plug - Japan", "Japan"), ("Spark Plug - Thai", "Thai")])
        japan.refresh_from_db()
        self.assertEqual(japan.selling_price, Decimal("20"))
        # ...but the main name is shared.
        self.client.post(url, {**data, "name": "Iridium Plug", "variation_name": "Thai"})
        self.assertEqual(names(), [("Iridium Plug - Japan", "Japan"), ("Iridium Plug - Thai", "Thai")])
        self.assertEqual(ProductVariationGroup.objects.get().name, "Iridium Plug")
        self.assertTrue(japan.activity_logs.filter(field_name="name", new_value="Iridium Plug - Japan").exists())

    def test_unknown_product_to_add_to(self):
        self.assertEqual(self.client.get(f"{CREATE}?variation_of=999999").status_code, 404)
        self.assertEqual(self.client.get(f"{CREATE}?variation_of=x").status_code, 404)

    def test_edit_replaces_specifications_and_keeps_old_details(self):
        product = make_product(color="Black")
        save_specifications(product, [("Finish", "Matte"), ("Grade", "A")])
        url = reverse("inventory:product_edit", args=[product.pk])
        self.assertContains(self.client.get(url), 'value="Matte"')
        self.client.post(url, {
            **self.shared, "sku": product.sku, "cost_price": 10, "selling_price": 99,
            **specs(("Finish", "Gloss"), ("Grip", "Rubber")),
        })
        product.refresh_from_db()
        self.assertEqual(self.specs_of(product), {"Finish": "Gloss", "Grip": "Rubber"})
        self.assertEqual(product.color, "Black")
        self.assertContains(self.client.get(reverse("inventory:product_detail", args=[product.pk])), "<td>Black</td>")
