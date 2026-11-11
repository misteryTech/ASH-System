"""Batch cost monitoring: cost trend per product, margins, average cost of
stock on hand and FIFO inventory value. Read-only helpers used by the
product page, the Cost Monitor page and the dashboards."""

from decimal import Decimal

from django.conf import settings
from django.db.models import DecimalField, ExpressionWrapper, F, OuterRef, Subquery, Sum

from .models import Product, StockBatch

ZERO = Decimal("0.00")
REMAINING_VALUE = ExpressionWrapper(
    F("quantity_remaining") * F("unit_cost"), output_field=DecimalField(max_digits=18, decimal_places=2)
)


def low_margin_threshold():
    return Decimal(str(settings.LOW_MARGIN_PERCENT))


def margin_percent(selling_price, cost):
    if not selling_price or cost is None:
        return None
    return (selling_price - cost) / selling_price * 100


def stock_cost_summary(product):
    """Average cost of the units on hand (weighted by remaining quantity) and
    the lowest-cost open batch, for the product page."""
    open_batches = list(product.batches.filter(quantity_remaining__gt=0))
    units = sum(b.quantity_remaining for b in open_batches)
    value = sum((b.quantity_remaining * b.unit_cost for b in open_batches), ZERO)
    lowest = min(open_batches, key=lambda b: (b.unit_cost, b.date_received, b.created_at, b.id), default=None)
    average = (value / units).quantize(Decimal("0.01")) if units else None
    return {
        "units": units,
        "value": value,
        "average_cost": average,
        "average_margin": None if average is None else product.selling_price - average,
        "average_margin_percent": margin_percent(product.selling_price, average),
        # Only worth marking when there is more than one open batch to compare.
        "lowest_open_batch_id": lowest.id if lowest and len(open_batches) > 1 else None,
    }


def inventory_value():
    """Value of all stock on hand at FIFO cost (sum of remaining × batch cost)."""
    return StockBatch.objects.filter(quantity_remaining__gt=0).aggregate(v=Sum(REMAINING_VALUE))["v"] or ZERO


def _latest_batch_products():
    latest = StockBatch.objects.filter(product=OuterRef("pk")).order_by("-created_at", "-id")
    return (
        Product.objects.filter(is_active=True, batches__isnull=False)
        .distinct()
        .select_related("category")
        .annotate(
            latest_batch_id=Subquery(latest.values("id")[:1]),
            latest_batch_number=Subquery(latest.values("batch_number")[:1]),
            latest_date_received=Subquery(latest.values("date_received")[:1]),
            latest_cost=Subquery(latest.values("unit_cost")[:1]),
            latest_previous_cost=Subquery(latest.values("previous_unit_cost")[:1]),
        )
        .order_by("name")
    )


def cost_monitor_rows():
    """One row per active product that has batches, describing its latest
    delivery's cost change and the margin at that cost."""
    threshold = low_margin_threshold()
    rows = []
    for p in _latest_batch_products():
        cost, previous = p.latest_cost, p.latest_previous_cost
        if previous is None:
            change = "FIRST"
        elif cost > previous:
            change = "HIGHER"
        elif cost < previous:
            change = "LOWER"
        else:
            change = "SAME"
        pct = margin_percent(p.selling_price, cost)
        rows.append(
            {
                "product": p,
                "batch_id": p.latest_batch_id,
                "batch_number": p.latest_batch_number,
                "date_received": p.latest_date_received,
                "latest_cost": cost,
                "previous_cost": previous,
                "change": change,
                "change_amount": None if previous is None else cost - previous,
                "change_percent": (cost - previous) / previous * 100 if previous else None,
                "margin": p.selling_price - cost,
                "margin_percent": pct,
                "low_margin": pct is None or pct < threshold,
            }
        )
    return rows


def cost_monitor_counts(rows=None):
    rows = cost_monitor_rows() if rows is None else rows
    return {
        "cost_up": sum(r["change"] == "HIGHER" for r in rows),
        "cost_down": sum(r["change"] == "LOWER" for r in rows),
        "low_margin": sum(r["low_margin"] for r in rows),
    }
