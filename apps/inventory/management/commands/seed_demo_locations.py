"""Add sample storage locations and place the demo products' stock in them.

    python manage.py seed_demo_locations

Two areas: "Store" (the selling floor) and "Stock Room" (back storage).
Each demo product (SKU DEMO-...) gets a usual location on a Store shelf, and
its deliveries (batches) are put away like this:

- a product with two deliveries: the older one in the Stock Room, the newer
  one on the Store shelf — so one sale can show units fetched from both;
- a product with one delivery: alternately Store or Stock Room.

Only empty locations are filled in, so running it again (or after real
locations were set) changes nothing. Stock quantities are never touched.
Locations are not shown at the POS; where units were fetched from shows in
the Inventory Activity Logs and on each batch's page.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from apps.inventory.models import InventoryActivityLog, Product, StorageLocation
from apps.inventory.services import record_activity

STORE = "Store"
STOCK_ROOM = "Stock Room"

LOCATIONS = [
    (STORE, "Front Shelf A", "Brake parts, filters and electrical, by the counter."),
    (STORE, "Front Shelf B", "Oils, fluids and accessories."),
    (STORE, "Counter Display", "Small, fast-moving items at the cashier."),
    (STOCK_ROOM, "Rack 1", "Back-up stock: brake parts and filters."),
    (STOCK_ROOM, "Rack 2", "Back-up stock: oils, fluids, batteries and tires."),
    (STOCK_ROOM, "Bin Area", "Small parts and accessories in bins."),
]

# Demo SKU prefix -> (Store shelf, Stock Room rack)
PLACES = {
    "DEMO-BRK": ("Front Shelf A", "Rack 1"),
    "DEMO-FLT": ("Front Shelf A", "Rack 1"),
    "DEMO-ELC": ("Front Shelf A", "Rack 2"),
    "DEMO-OIL": ("Front Shelf B", "Rack 2"),
    "DEMO-TIR": ("Front Shelf B", "Rack 2"),
    "DEMO-ACC": ("Counter Display", "Bin Area"),
}


def get_location(area, name, description=""):
    location = StorageLocation.objects.filter(area=area, name=name).first()
    if location is None:
        location = StorageLocation(area=area, name=name, description=description)
        location.full_clean()
        location.save()
    return location


class Command(BaseCommand):
    help = "Add Store / Stock Room demo locations and place the DEMO- products' stock in them. Safe to run again."

    def handle(self, *args, **options):
        places = {(area, name): get_location(area, name, note) for area, name, note in LOCATIONS}
        products_set = batches_set = 0

        products = Product.objects.filter(sku__startswith="DEMO-").order_by("sku")
        for index, product in enumerate(products):
            shelf_name, rack_name = PLACES.get(product.sku[:8], ("Front Shelf B", "Bin Area"))
            shelf, rack = places[(STORE, shelf_name)], places[(STOCK_ROOM, rack_name)]
            with transaction.atomic():
                if product.location_id is None:
                    product.location = shelf
                    product.save(update_fields=["location", "updated_at"])
                    record_activity(
                        user=None, action=InventoryActivityLog.Action.PRODUCT_UPDATED, product=product,
                        field_name="location", previous_value="", new_value=str(shelf),
                        remarks="Demo location (seed_demo_locations).",
                    )
                    products_set += 1

                batches = list(product.batches.order_by("date_received", "created_at", "id"))
                for position, batch in enumerate(batches):
                    if batch.location_id is not None:
                        continue
                    if len(batches) > 1:
                        # older deliveries in the back, the newest on the shelf
                        batch.location = shelf if position == len(batches) - 1 else rack
                    else:
                        batch.location = shelf if index % 2 == 0 else rack
                    batch.save(update_fields=["location"])
                    batches_set += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Done: {len(LOCATIONS)} demo locations ready; {products_set} product(s) and "
                f"{batches_set} batch(es) placed."
            )
        )
