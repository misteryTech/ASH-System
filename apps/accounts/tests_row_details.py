from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.inventory.tests.helpers import make_product, make_user
from apps.sales.models import Customer
from apps.sales.services import create_sale
from apps.sales.tests import next_ref, stocked_product


class RowDetailsTests(TestCase):
    def test_every_page_loads_the_row_detail_window(self):
        self.client.force_login(make_user(User.Roles.ADMIN))
        page = self.client.get(reverse("inventory:product_list")).content.decode()
        self.assertIn('id="rowDetailModal"', page)
        self.assertRegex(page, r"assets/js/table_details\.js\?v=\d+")

    def test_product_rows_carry_extra_details(self):
        make_product(name="Brake Pad", part_number="BP-77", cost_price="40.00")
        self.client.force_login(make_user(User.Roles.INVENTORY))
        resp = self.client.get(reverse("inventory:product_list"))
        self.assertContains(resp, '<tr data-detail-title="Brake Pad">')
        self.assertContains(resp, '<template class="row-details">')
        self.assertContains(resp, "BP-77")

    def test_sale_rows_list_their_items(self):
        product = stocked_product(qty=5, name="Spark Plug")
        cashier = make_user(User.Roles.CASHIER)
        create_sale(cashier=cashier, lines=[(product.pk, 2)], payment_method="CARD", payment_reference=next_ref())
        self.client.force_login(make_user(User.Roles.OWNER))
        resp = self.client.get(reverse("sales:sale_list"))
        self.assertContains(resp, "2 × Spark Plug")

    def test_customer_rows_show_address_and_notes(self):
        Customer.objects.create(name="Maria", address="12 Rizal St.", notes="Prefers GCash")
        self.client.force_login(make_user(User.Roles.CASHIER))
        resp = self.client.get(reverse("sales:customer_list"))
        self.assertContains(resp, "12 Rizal St.")
        self.assertContains(resp, "Prefers GCash")

    def test_fill_in_tables_are_opted_out(self):
        for path in ("templates/users/role_permissions.html", "templates/store/settings.html",
                     "templates/inventory/_registered_variations.html"):
            text = (Path(settings.BASE_DIR) / path).read_text(encoding="utf-8")
            self.assertIn("<table data-no-details", text, path)

    def test_script_rules(self):
        script = (Path(settings.BASE_DIR) / "static/assets/js/table_details.js").read_text(encoding="utf-8")
        self.assertIn('table.closest("[data-no-details], .modal")', script)
        self.assertIn('template.row-details', script)
        self.assertIn('"dblclick"', script)
