"""Create one opening-balance batch for every product that has stock but no
batches yet, so existing stock enters the FIFO system.

Safe to run twice: products that already have any batch are skipped.
Reverse: removes only opening-balance batches that nothing has been taken from.
"""

import datetime

from django.db import migrations
from django.db.models import F
from django.utils import timezone


def create_opening_batches(apps, schema_editor):
    Product = apps.get_model("inventory", "Product")
    StockBatch = apps.get_model("inventory", "StockBatch")

    products = Product.objects.filter(quantity_on_hand__gt=0, batches__isnull=True).order_by("created_at", "id")
    for product in products:
        if product.created_at:
            received = timezone.localdate(product.created_at) if timezone.is_aware(product.created_at) else product.created_at.date()
        else:
            received = datetime.date.today()

        stem = f"OPEN-{received:%Y%m%d}-"
        last = (
            StockBatch.objects.filter(batch_number__startswith=stem)
            .order_by("-batch_number")
            .values_list("batch_number", flat=True)
            .first()
        )
        sequence = int(last.rsplit("-", 1)[1]) + 1 if last else 1

        StockBatch.objects.create(
            batch_number=f"{stem}{sequence:06d}",
            product=product,
            quantity_received=product.quantity_on_hand,
            quantity_remaining=product.quantity_on_hand,
            unit_cost=product.cost_price,
            date_received=received,
            is_opening_balance=True,
            received_by=product.created_by,
            remarks="Opening balance (stock on hand before FIFO tracking).",
        )


def remove_unused_opening_batches(apps, schema_editor):
    StockBatch = apps.get_model("inventory", "StockBatch")
    StockBatch.objects.filter(
        is_opening_balance=True,
        consumptions__isnull=True,
        quantity_remaining=F("quantity_received"),
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("inventory", "0005_stockbatch_batchconsumption_and_more"),
    ]

    operations = [
        migrations.RunPython(create_opening_batches, remove_unused_opening_batches),
    ]
