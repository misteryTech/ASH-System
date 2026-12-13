import datetime
from decimal import Decimal

from django.test import TestCase

from apps.accounts.models import User
from apps.inventory.models import Product
from apps.inventory.services import save_product_with_price_history
from apps.inventory.stock_fifo import receive_stock

from .helpers import make_product, make_user


class ProductEditTests(TestCase):
    def setUp(self):
        self.user = make_user(User.Roles.INVENTORY)

    def test_edit_does_not_overwrite_stock_received_meanwhile(self):
        product = make_product(created_by=self.user)
        stale = Product.objects.get(pk=product.pk)  # edit form loaded here
        receive_stock(
            product=product, quantity=50, unit_cost=Decimal("10.00"),
            date_received=datetime.date.today(), user=self.user,
        )

        stale.color = "Black"
        save_product_with_price_history(stale, self.user)

        product.refresh_from_db()
        self.assertEqual(product.color, "Black")
        self.assertEqual(product.quantity_on_hand, 50)
        self.assertEqual(stale.quantity_on_hand, 50)

    def test_product_without_creator_can_still_be_edited(self):
        creator = make_user(User.Roles.INVENTORY)
        product = make_product(created_by=creator)
        creator.delete()  # created_by becomes NULL
        product.refresh_from_db()
        self.assertIsNone(product.created_by_id)

        product.color = "Red"
        save_product_with_price_history(product, self.user)

        product.refresh_from_db()
        self.assertEqual(product.color, "Red")
        self.assertIsNone(product.created_by_id)
        self.assertEqual(product.updated_by, self.user)
