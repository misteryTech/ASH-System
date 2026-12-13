from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.inventory.tests.helpers import make_product, make_user
from apps.inventory.utils import barcode_value_for, label_barcode_value, split_label_code


class LabelPriceCodeTests(TestCase):
    def test_label_value_carries_the_selling_price(self):
        product = make_product(sku="BRK-001", selling_price=Decimal("125.5"))
        self.assertEqual(label_barcode_value(product), "BRK-001*125.50")
        product.barcode_number = "4800016644443"
        self.assertEqual(label_barcode_value(product, Decimal("99")), "4800016644443*99.00")

    def test_split_round_trip_and_plain_codes(self):
        self.assertEqual(split_label_code(" BRK-001*125.50 "), ("BRK-001", Decimal("125.50")))
        self.assertEqual(split_label_code("BRK-001"), ("BRK-001", None))
        self.assertEqual(split_label_code("A*B"), ("A*B", None))  # not a price
        self.assertEqual(split_label_code("BRK*1*20.00"), ("BRK*1", Decimal("20.00")))
        self.assertEqual(split_label_code(""), ("", None))

    def test_label_image_and_plain_image_both_render(self):
        product = make_product(selling_price=Decimal("100"))
        self.client.force_login(make_user(User.Roles.INVENTORY))
        url = reverse("inventory:product_barcode_image", args=[product.pk])
        plain, label = self.client.get(url), self.client.get(url + "?label=1")
        self.assertEqual((plain["Content-Type"], label["Content-Type"]), ("image/png", "image/png"))
        self.assertNotEqual(plain.content, label.content)

    def test_print_page_uses_the_priced_barcode(self):
        product = make_product(selling_price=Decimal("100"))
        self.client.force_login(make_user(User.Roles.INVENTORY))
        resp = self.client.get(reverse("inventory:product_barcode_print", args=[product.pk]))
        self.assertContains(resp, reverse("inventory:product_barcode_image", args=[product.pk]) + "?label=1")

    def test_scanning_a_label_into_product_search_finds_the_product(self):
        product = make_product(sku="SPK-777", name="Spark Plug Iridium", selling_price=Decimal("250"))
        make_product(sku="OIL-001", name="Engine Oil")
        self.client.force_login(make_user(User.Roles.INVENTORY))
        # The once-a-day Low Stock pop-up would list the unstocked Engine Oil; it was already shown today.
        session = self.client.session
        session["low_stock_prompt_shown_on"] = timezone.localdate().isoformat()
        session.save()
        resp = self.client.get(reverse("inventory:product_list"), {"q": label_barcode_value(product)})
        self.assertContains(resp, "Spark Plug Iridium")
        self.assertNotContains(resp, "Engine Oil")


class PosLabelCheckTests(TestCase):
    def test_pos_script_checks_label_price(self):
        script = (Path(settings.BASE_DIR) / "static/assets/js/pos.js").read_text(encoding="utf-8")
        self.assertIn("Label price does not match", script)
        self.assertIn("focusCancel: true", script)
        self.assertIn(r"const LABEL_PRICE = /^(.+)\*(\d{1,9}\.\d{2})$/;", script)

    def test_pos_codes_match_the_label_prefix(self):
        # The POS looks up the part before "*" in the same codes it is given.
        product = make_product(sku="FLT-010", selling_price=Decimal("80"))
        code, price = split_label_code(label_barcode_value(product))
        self.assertEqual(code, barcode_value_for(product))
        self.assertEqual(price, Decimal("80.00"))
