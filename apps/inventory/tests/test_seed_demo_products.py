from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.accounts.models import User
from apps.inventory.management.commands.seed_demo_products import PRODUCTS
from apps.inventory.models import Product, StockBatch

from .helpers import make_user


class SeedDemoProductsTests(TestCase):
    def test_adds_sellable_products_once(self):
        make_user(User.Roles.ADMIN)
        call_command("seed_demo_products", stdout=StringIO())
        demo = Product.objects.filter(sku__startswith="DEMO-")
        self.assertEqual(demo.count(), len(PRODUCTS))
        for product in demo:
            batches = sum(b.quantity_remaining for b in product.batches.all())
            self.assertEqual(product.quantity_on_hand, batches, product.sku)
            self.assertGreater(product.selling_price, product.cost_price, product.sku)
        self.assertEqual(Product.objects.get(sku="DEMO-FLT-003").quantity_on_hand, 0)  # out of stock
        batch_count = StockBatch.objects.count()

        out = StringIO()
        call_command("seed_demo_products", stdout=out)
        self.assertIn(f"0 demo product(s) added, {len(PRODUCTS)} already existed", out.getvalue())
        self.assertEqual(StockBatch.objects.count(), batch_count)
