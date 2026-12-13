"""Counter orders: customers pick items on the public Shop page and pay at
the counter.

Placing an order reserves nothing: stock and prices are checked again when
the cashier completes the sale at the POS (sales.services.create_sale). An
order still waiting at the end of its day expires."""

import datetime
import re
import secrets

from django.db import IntegrityError, transaction
from django.db.models import Max
from django.utils import timezone

from apps.inventory.models import Product

from .models import CounterOrder, CounterOrderItem
from .services import unit_price

MAX_LINES = 50
MAX_QTY = 99
SCAN_CODE = re.compile(r"^ORD-(\d+)$", re.IGNORECASE)  # CounterOrder.scan_code


class OrderError(Exception):
    pass


def _name(user):
    return (user.get_full_name() or user.username) if user else ""


def shop_products():
    """What the Shop page sells: active products with a selling price."""
    return Product.objects.filter(is_active=True, selling_price__gt=0)


def _clean_lines(lines):
    merged = {}
    try:
        for product_id, qty in lines:
            product_id, qty = int(product_id), int(qty)
            if qty <= 0:
                continue
            merged[product_id] = merged.get(product_id, 0) + qty
    except (TypeError, ValueError):
        raise OrderError("Your cart could not be read. Please refresh the page and try again.")
    if not merged:
        raise OrderError("Your cart is empty.")
    if len(merged) > MAX_LINES:
        raise OrderError(f"An order can have up to {MAX_LINES} different items.")
    return merged


def place_order(*, lines, name="", phone="", note=""):
    """Create a pending order from [(product_id, qty), ...]. Returns it."""
    wanted = _clean_lines(lines)
    products = {p.pk: p for p in shop_products().filter(pk__in=wanted)}
    rows, problems = [], []
    for product_id, qty in wanted.items():
        product = products.get(product_id)
        if product is None:
            problems.append("An item in your cart is no longer sold. Please remove it.")
            continue
        if qty > MAX_QTY:
            problems.append(f"{product.name}: up to {MAX_QTY} per order.")
        elif product.quantity_on_hand <= 0:
            problems.append(f"{product.name} is out of stock.")
        elif qty > product.quantity_on_hand:
            problems.append(f"{product.name}: only {product.quantity_on_hand} left.")
        price = unit_price(product)
        rows.append((product, qty, price))
    if problems:
        raise OrderError(" ".join(dict.fromkeys(problems)))

    today = timezone.localdate()
    for _attempt in range(5):
        try:
            with transaction.atomic():
                last = CounterOrder.objects.filter(order_date=today).aggregate(n=Max("number"))["n"] or 0
                order = CounterOrder.objects.create(
                    order_date=today, number=last + 1, token=secrets.token_urlsafe(18)[:24],
                    customer_name=(name or "").strip()[:100], customer_phone=(phone or "").strip()[:30],
                    note=(note or "").strip()[:255],
                    item_count=sum(qty for _, qty, _ in rows),
                    total=sum((price * qty for _, qty, price in rows), 0),
                )
                CounterOrderItem.objects.bulk_create([
                    CounterOrderItem(order=order, product=p, product_name=p.name, unit_price=price,
                                     quantity=qty, line_total=price * qty)
                    for p, qty, price in rows
                ])
                return order
        except IntegrityError:
            continue  # another order took the same number; try the next one
    raise OrderError("The order could not be saved. Please try again.")


def order_id_from_scan(value):
    """The order id in a scanned slip barcode ("ORD-42"), or None."""
    match = SCAN_CODE.match((value or "").strip())
    return int(match.group(1)) if match else None


def expire_old_orders(today=None):
    """Orders still waiting from an earlier day expire."""
    today = today or timezone.localdate()
    return CounterOrder.objects.filter(status=CounterOrder.Status.PENDING, order_date__lt=today).update(
        status=CounterOrder.Status.EXPIRED
    )


def pending_order(order_id):
    """The order, locked, if it is still waiting; else OrderError."""
    order = CounterOrder.objects.select_for_update().filter(pk=order_id).first()
    if order is None:
        raise OrderError("That counter order was not found.")
    if order.order_date < timezone.localdate() and order.status == CounterOrder.Status.PENDING:
        order.status = CounterOrder.Status.EXPIRED
        order.save(update_fields=["status"])
    if order.status != CounterOrder.Status.PENDING:
        raise OrderError(f"Order {order.code} is already {order.get_status_display().lower()}.")
    return order


def mark_paid(order, sale, user):
    order.status = CounterOrder.Status.PAID
    order.sale = sale
    order.handled_by, order.handled_by_name, order.handled_at = user, _name(user), timezone.now()
    order.save(update_fields=["status", "sale", "handled_by", "handled_by_name", "handled_at"])


def cancel(order_id, user, reason):
    reason = (reason or "").strip()
    if not reason:
        raise OrderError("Give the reason for cancelling the order.")
    with transaction.atomic():
        order = pending_order(order_id)
        order.status = CounterOrder.Status.CANCELLED
        order.cancel_reason = reason[:255]
        order.handled_by, order.handled_by_name, order.handled_at = user, _name(user), timezone.now()
        order.save(update_fields=["status", "cancel_reason", "handled_by", "handled_by_name", "handled_at"])
    return order


# ---------------------------------------------------------------- queue

DONE_SHOWN_MINUTES = 10  # paid orders stay on the display board this long


def call(order_id, user):
    """Call a waiting order to the counter (shown and announced on the
    queue display). Calling again re-announces it."""
    with transaction.atomic():
        order = pending_order(order_id)
        order.serving_by_name = _name(user)
        order.serving_at = timezone.now()
        order.save(update_fields=["serving_by_name", "serving_at"])
    return order


def queue_board(now=None):
    """Today's queue for the public display: order numbers only."""
    now = now or timezone.now()
    today = timezone.localdate()
    expire_old_orders(today)
    todays = CounterOrder.objects.filter(order_date=today)
    pending = list(todays.filter(status=CounterOrder.Status.PENDING).order_by("created_at"))
    serving = sorted((o for o in pending if o.serving_at), key=lambda o: o.serving_at, reverse=True)
    recent = now - datetime.timedelta(minutes=DONE_SHOWN_MINUTES)
    done = todays.filter(status=CounterOrder.Status.PAID, handled_at__gte=recent).order_by("-handled_at")[:12]
    return {
        "serving": [{"code": o.code, "calledAt": o.serving_at.isoformat()} for o in serving],
        "waiting": [o.code for o in pending if not o.serving_at],
        "done": [o.code for o in done],
    }


def _minutes(delta):
    return round(delta.total_seconds() / 60, 1)


def queue_stats(today=None):
    """Today's figures for the staff queue dashboard."""
    today = today or timezone.localdate()
    now = timezone.now()
    expire_old_orders(today)
    orders = list(CounterOrder.objects.filter(order_date=today).select_related("sale").order_by("created_at"))
    by_status = {value: [o for o in orders if o.status == value] for value in CounterOrder.Status.values}
    pending = by_status[CounterOrder.Status.PENDING]
    paid = by_status[CounterOrder.Status.PAID]
    waits = [o.serving_at - o.created_at for o in orders if o.serving_at]
    serve_times = [o.handled_at - o.created_at for o in paid if o.handled_at]
    hours = {}
    for o in orders:
        hour = timezone.localtime(o.created_at).hour
        hours[hour] = hours.get(hour, 0) + 1
    first, last = (min(hours), max(hours)) if hours else (8, 17)
    return {
        "total": len(orders),
        "waiting": [o for o in pending if not o.serving_at],
        "serving": [o for o in pending if o.serving_at],
        "paid_count": len(paid),
        "paid_amount": sum((o.sale.total for o in paid if o.sale_id), 0),
        "cancelled_count": len(by_status[CounterOrder.Status.CANCELLED]),
        "expired_count": len(by_status[CounterOrder.Status.EXPIRED]),
        "avg_wait": _minutes(sum(waits, datetime.timedelta()) / len(waits)) if waits else None,
        "avg_serve": _minutes(sum(serve_times, datetime.timedelta()) / len(serve_times)) if serve_times else None,
        "longest_wait": _minutes(now - pending[0].created_at) if pending else None,
        "hourly": [{"hour": h, "count": hours.get(h, 0)} for h in range(first, last + 1)],
        "recent": [o for o in reversed(orders) if o.status != CounterOrder.Status.PENDING][:15],
    }
