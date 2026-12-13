"""Products at or below their reorder level, with a suggested order quantity.

Used by the Low Stock page, the once-a-day pop-up for Inventory users and
the sidebar badge.

Suggested order = enough to cover the last 30 days of sales or to reach
twice the reorder level, whichever is more, minus what is on hand (at least 1).
"""

import datetime

from django.db.models import F, Sum
from django.utils import timezone

from .models import Product, StockBatch

SALES_WINDOW_DAYS = 30


def low_stock_queryset():
    return Product.objects.filter(is_active=True, quantity_on_hand__lte=F("reorder_level"))


def low_stock_count():
    return low_stock_queryset().count()


def suggested_order(on_hand, reorder_level, sold_recently):
    return max(reorder_level * 2 - on_hand, sold_recently - on_hand, 1)


def low_stock_rows(products=None, limit=None):
    """[{product, on_hand, reorder_level, out, sold_30, suggested, last_batch}],
    out-of-stock first, then the emptiest relative to the reorder level."""
    from apps.sales.models import SaleItem

    products = list(
        (products if products is not None else low_stock_queryset()).select_related("location", "category")
    )
    products.sort(key=lambda p: (p.quantity_on_hand > 0, p.quantity_on_hand / (p.reorder_level or 1), p.name.lower()))
    if limit:
        products = products[:limit]
    ids = [p.pk for p in products]
    since = timezone.now() - datetime.timedelta(days=SALES_WINDOW_DAYS)
    sold = dict(
        SaleItem.objects.filter(product_id__in=ids, sale__created_at__gte=since, sale__voided_at__isnull=True)
        .values("product_id").annotate(total=Sum("quantity")).values_list("product_id", "total")
    )
    last_batches = {}
    for batch in (
        StockBatch.objects.filter(product_id__in=ids, is_opening_balance=False)
        .select_related("supplier").order_by("product_id", "-date_received", "-id")
    ):
        last_batches.setdefault(batch.product_id, batch)
    rows = []
    for product in products:
        sold_30 = sold.get(product.pk, 0)
        rows.append({
            "product": product,
            "on_hand": product.quantity_on_hand,
            "reorder_level": product.reorder_level,
            "out": product.quantity_on_hand == 0,
            "sold_30": sold_30,
            "suggested": suggested_order(product.quantity_on_hand, product.reorder_level, sold_30),
            "last_batch": last_batches.get(product.pk),
        })
    return rows
