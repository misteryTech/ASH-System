"""Add sample (dummy) products with stock, for trying out the POS.

    python manage.py seed_demo_products

Every demo product has a SKU starting with DEMO-. Running it again skips the
products that already exist. Stock goes in through stock_fifo.receive_stock,
so batches, costs and the activity log look exactly like real receipts.
To hide demo products later, deactivate them (Products → Edit → Active).
"""

import datetime
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.inventory.models import Brand, Category, InventoryActivityLog, Product, Supplier
from apps.inventory.services import record_activity, save_product_with_price_history
from apps.inventory.stock_fifo import receive_stock
from apps.inventory.validators import normalize_name

DEMO_SUPPLIER = "Demo Auto Supply"

# (sku, name, category, brand, unit, cost, selling, discounted, reorder, deliveries)
# deliveries: [(quantity, unit cost, days ago)] — two deliveries show FIFO cost changes.
PRODUCTS = [
    ("DEMO-BRK-001", "Brake Pad Set Front (Toyota Vios)", "Brake Parts", "Bendix", "SET",
     "850.00", "1350.00", None, 5, [(6, "820.00", 30), (8, "850.00", 3)]),
    ("DEMO-BRK-002", "Brake Fluid DOT 4 500ml", "Brake Parts", "Bosch", "PCS",
     "180.00", "290.00", None, 10, [(24, "180.00", 10)]),
    ("DEMO-BRK-003", "Brake Shoe Rear (Mitsubishi Mirage)", "Brake Parts", "Bendix", "SET",
     "620.00", "980.00", "899.00", 4, [(3, "620.00", 12)]),
    ("DEMO-OIL-001", "Engine Oil 10W-40 Semi-Synthetic 1L", "Engine Oil & Fluids", "Castrol", "PCS",
     "310.00", "450.00", None, 12, [(20, "300.00", 40), (30, "310.00", 5)]),
    ("DEMO-OIL-002", "Engine Oil 20W-50 Motorcycle 1L", "Engine Oil & Fluids", "Shell", "PCS",
     "230.00", "340.00", "320.00", 12, [(36, "230.00", 8)]),
    ("DEMO-OIL-003", "Coolant Pre-Mixed Green 1L", "Engine Oil & Fluids", "Prestone", "PCS",
     "160.00", "250.00", None, 8, [(18, "160.00", 15)]),
    ("DEMO-FLT-001", "Oil Filter (Toyota / Honda)", "Filters", "Denso", "PCS",
     "150.00", "260.00", None, 10, [(25, "150.00", 6)]),
    ("DEMO-FLT-002", "Air Filter Element (Honda City)", "Filters", "Denso", "PCS",
     "380.00", "590.00", None, 5, [(2, "380.00", 20)]),
    ("DEMO-FLT-003", "Cabin Air Filter Activated Carbon", "Filters", "Bosch", "PCS",
     "290.00", "480.00", None, 5, []),
    ("DEMO-ELC-001", "Spark Plug Iridium", "Electrical", "NGK", "PCS",
     "420.00", "650.00", None, 8, [(16, "400.00", 25), (12, "420.00", 2)]),
    ("DEMO-ELC-002", "Car Battery NS40 Maintenance-Free", "Electrical", "Motolite", "PCS",
     "3200.00", "4250.00", None, 2, [(4, "3200.00", 9)]),
    ("DEMO-ELC-003", "Headlight Bulb H4 12V 60/55W", "Electrical", "Philips", "PCS",
     "180.00", "320.00", None, 10, [(30, "180.00", 4)]),
    ("DEMO-ELC-004", "Fuse Assortment Kit (Blade, 120 pcs)", "Electrical", "Generic", "BOX",
     "220.00", "380.00", None, 3, [(7, "220.00", 14)]),
    ("DEMO-TIR-001", "Motorcycle Tire 80/90-17 Tubeless", "Tires & Wheels", "IRC", "PCS",
     "1150.00", "1650.00", None, 4, [(10, "1150.00", 7)]),
    ("DEMO-TIR-002", "Tire Valve Stem (Pack of 4)", "Tires & Wheels", "Generic", "SET",
     "60.00", "120.00", None, 10, [(40, "60.00", 18)]),
    ("DEMO-ACC-001", "Wiper Blade 22 inch", "Accessories", "Bosch", "PCS",
     "260.00", "420.00", "380.00", 6, [(14, "260.00", 11)]),
    ("DEMO-ACC-002", "Microfiber Cleaning Cloth (3 pcs)", "Accessories", "Generic", "SET",
     "90.00", "180.00", None, 10, [(50, "90.00", 16)]),
    ("DEMO-ACC-003", "Car Air Freshener Vent Clip", "Accessories", "Little Trees", "PCS",
     "55.00", "110.00", None, 15, [(60, "55.00", 21)]),
]


def _get_or_create_named(model, name, **extra):
    normalized = normalize_name(name)
    obj = model.objects.filter(normalized_name=normalized).first()
    if obj is None:
        obj = model.objects.create(name=name, normalized_name=normalized, **extra)
    return obj


class Command(BaseCommand):
    help = "Add sample products (SKU DEMO-...) with stock for trying out the POS. Safe to run again."

    def add_arguments(self, parser):
        parser.add_argument(
            "--user", help="Username recorded as creator/receiver (default: first active Administrator)."
        )

    def handle(self, *args, **options):
        user = self._pick_user(options.get("user"))
        supplier = _get_or_create_named(Supplier, DEMO_SUPPLIER, contact_person="Demo Contact")
        today = timezone.localdate()
        created = skipped = 0

        for sku, name, category_name, brand_name, unit, cost, selling, discounted, reorder, deliveries in PRODUCTS:
            if Product.all_objects.filter(sku=sku).exists():
                skipped += 1
                continue
            with transaction.atomic():
                product = Product(
                    sku=sku,
                    name=name,
                    category=_get_or_create_named(Category, category_name),
                    brand=_get_or_create_named(Brand, brand_name),
                    unit_of_measurement=unit,
                    cost_price=Decimal(cost),
                    selling_price=Decimal(selling),
                    discounted_price=Decimal(discounted) if discounted else None,
                    reorder_level=reorder,
                    short_description="Demo product for trying out the POS.",
                )
                save_product_with_price_history(product, user)
                record_activity(
                    user=user, action=InventoryActivityLog.Action.PRODUCT_CREATED, product=product,
                    remarks="Demo product (seed_demo_products).",
                )
                for quantity, unit_cost, days_ago in deliveries:
                    receive_stock(
                        product=product, quantity=quantity, unit_cost=Decimal(unit_cost),
                        date_received=today - datetime.timedelta(days=days_ago), user=user,
                        supplier=supplier, invoice_number=f"DEMO-DR-{days_ago:03d}",
                        remarks="Demo stock.",
                    )
            product.refresh_from_db()
            created += 1
            self.stdout.write(f"  + {sku}  {name}  — {product.quantity_on_hand} in stock @ ₱{product.selling_price}")

        self.stdout.write(self.style.SUCCESS(f"Done: {created} demo product(s) added, {skipped} already existed."))

    def _pick_user(self, username):
        if username:
            user = User.objects.filter(username=username).first()
            if user is None:
                raise CommandError(f"No user named '{username}'.")
            return user
        user = User.objects.filter(role=User.Roles.ADMIN, is_active=True).order_by("pk").first()
        if user is None:
            raise CommandError("No active Administrator found; pass --user <username>.")
        return user
