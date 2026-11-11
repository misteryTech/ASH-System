"""Create notifications for Administrators.

Call notify_admins() from the place an event happens. It runs inside the
caller's transaction, so if the operation rolls back, so does its
notification (no alerts about things that never happened).
"""

import datetime

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .models import Notification

Category = Notification.Category
Level = Notification.Level

EXPIRY_WARNING_DAYS = 30


def admin_recipients(exclude=None):
    """Active Administrators (and superusers), optionally minus the person
    who triggered the event — they already know what they just did."""
    from apps.accounts.models import User

    users = User.objects.filter(is_active=True).filter(Q(role=User.Roles.ADMIN) | Q(is_superuser=True))
    if exclude is not None and getattr(exclude, "pk", None):
        users = users.exclude(pk=exclude.pk)
    return list(users)


def notify_admins(*, category, title, message="", url="", level=Level.INFO, dedupe_key="", exclude=None):
    """Send one notification to every Administrator. With a dedupe_key, an
    admin who has ever received that key (read or not) is skipped."""
    recipients = admin_recipients(exclude=exclude)
    if dedupe_key:
        already = set(
            Notification.objects.filter(dedupe_key=dedupe_key, recipient__in=recipients).values_list(
                "recipient_id", flat=True
            )
        )
        recipients = [u for u in recipients if u.pk not in already]
    return Notification.objects.bulk_create(
        [
            Notification(
                recipient=user, category=category, level=level, title=title[:150],
                message=message, url=url[:300], dedupe_key=dedupe_key,
            )
            for user in recipients
        ]
    )


def _actor_name(user):
    if user is None:
        return "System"
    return user.get_full_name() or user.username


def _peso(value):
    return f"₱{value:,.2f}"


# ---------- Inventory events ----------


def stock_received(batch, user):
    product = batch.product
    supplier = f" from {batch.supplier.name}" if batch.supplier_id else ""
    notify_admins(
        category=Category.RECEIVED,
        level=Level.SUCCESS,
        title=f"Stock received: {product.name}",
        message=(
            f"{_actor_name(user)} received {batch.quantity_received} unit(s){supplier} "
            f"@ {_peso(batch.unit_cost)} — batch {batch.batch_number}."
        ),
        url=reverse("inventory:stock_batch_detail", args=[batch.pk]),
        exclude=user,
    )


def cost_alerts_for_batch(batch, low_margin_percent):
    """▲ Higher cost than the previous delivery, and/or margin below the threshold."""
    product = batch.product
    url = reverse("inventory:stock_batch_detail", args=[batch.pk])
    if batch.cost_change == "HIGHER":
        notify_admins(
            category=Category.COST,
            level=Level.WARNING,
            title=f"Cost went up: {product.name}",
            message=(
                f"Batch {batch.batch_number} cost {_peso(batch.unit_cost)}, up from {_peso(batch.previous_unit_cost)} "
                f"(+{batch.cost_change_percent:.1f}%)."
            ),
            url=url,
            dedupe_key=f"cost_up:{batch.pk}",
        )
    pct = batch.margin_percent
    if pct is not None and pct < low_margin_percent:
        notify_admins(
            category=Category.COST,
            level=Level.DANGER if pct <= 0 else Level.WARNING,
            title=f"Low margin: {product.name}",
            message=(
                f"Batch {batch.batch_number}: cost {_peso(batch.unit_cost)} vs selling price "
                f"{_peso(product.selling_price)} — margin {pct:.1f}% (below {low_margin_percent:g}%)."
            ),
            url=url,
            dedupe_key=f"low_margin:{batch.pk}",
        )


def stock_level_changed(product, before, after):
    """Alert when stock crosses into low stock or runs out."""
    url = reverse("inventory:product_detail", args=[product.pk])
    today = timezone.localdate().isoformat()
    if after == 0 and before > 0:
        notify_admins(
            category=Category.STOCK,
            level=Level.DANGER,
            title=f"Out of stock: {product.name}",
            message=f"{product.sku} has no units left (reorder level {product.reorder_level}).",
            url=url,
            dedupe_key=f"out_of_stock:{product.pk}:{today}",
        )
    elif 0 < after <= product.reorder_level < before:
        notify_admins(
            category=Category.STOCK,
            level=Level.WARNING,
            title=f"Low stock: {product.name}",
            message=f"{product.sku} is down to {after} unit(s) — at or below its reorder level of {product.reorder_level}.",
            url=url,
            dedupe_key=f"low_stock:{product.pk}:{today}",
        )


def check_expiring_batches(today=None):
    """Alert once per batch when stock is expiring within EXPIRY_WARNING_DAYS,
    and once more when it has expired. Safe to run any number of times."""
    from apps.inventory.models import StockBatch

    today = today or timezone.localdate()
    horizon = today + datetime.timedelta(days=EXPIRY_WARNING_DAYS)
    batches = StockBatch.objects.select_related("product").filter(
        quantity_remaining__gt=0, expiry_date__isnull=False, expiry_date__lte=horizon
    )
    for batch in batches:
        url = reverse("inventory:stock_batch_detail", args=[batch.pk])
        if batch.expiry_date < today:
            notify_admins(
                category=Category.STOCK,
                level=Level.DANGER,
                title=f"Expired stock: {batch.product.name}",
                message=(
                    f"Batch {batch.batch_number} expired on {batch.expiry_date:%b %d, %Y} "
                    f"with {batch.quantity_remaining} unit(s) still on hand."
                ),
                url=url,
                dedupe_key=f"expired:{batch.pk}",
            )
        else:
            days = (batch.expiry_date - today).days
            notify_admins(
                category=Category.STOCK,
                level=Level.WARNING,
                title=f"Expiring soon: {batch.product.name}",
                message=(
                    f"Batch {batch.batch_number} expires {'today' if days == 0 else f'in {days} day(s)'} "
                    f"({batch.expiry_date:%b %d, %Y}) — {batch.quantity_remaining} unit(s) left."
                ),
                url=url,
                dedupe_key=f"expiring:{batch.pk}",
            )


def product_created(product, user):
    notify_admins(
        category=Category.PRODUCT,
        title=f"Product created: {product.name}",
        message=f"{_actor_name(user)} added {product.name} (SKU {product.sku}).",
        url=reverse("inventory:product_detail", args=[product.pk]),
        exclude=user,
    )


def product_deactivated(product, user):
    notify_admins(
        category=Category.PRODUCT,
        level=Level.WARNING,
        title=f"Product deactivated: {product.name}",
        message=f"{_actor_name(user)} deactivated {product.name} (SKU {product.sku}).",
        url=reverse("inventory:product_detail", args=[product.pk]),
        exclude=user,
    )


# ---------- User events ----------


def user_changed(target, actor, action):
    """action: "created", "updated", "deactivated" or "reactivated"."""
    level = {"deactivated": Level.WARNING, "reactivated": Level.SUCCESS}.get(action, Level.INFO)
    notify_admins(
        category=Category.USER,
        level=level,
        title=f"User {action}: {target.username}",
        message=f"{_actor_name(actor)} {action} {target.get_full_name() or target.username} ({target.get_role_display()}).",
        url=reverse("accounts:user_detail", args=[target.pk]),
        exclude=actor,
    )
