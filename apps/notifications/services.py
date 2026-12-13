"""Create notifications for Administrators and Owners.

Owners get the same feed so they can monitor the business (sales, discounts,
price changes, stock, staff changes); admin-only chores such as password
reset requests stay with Administrators (owners=False).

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


def admin_recipients(exclude=None, owners=True, inventory=False):
    """Active Administrators (and superusers), plus Owners unless owners=False,
    plus Inventory In-Charges when inventory=True (stock alerts), optionally
    minus the person who triggered the event — they already know what they
    just did."""
    from apps.accounts.models import User

    who = Q(role=User.Roles.ADMIN) | Q(is_superuser=True)
    if owners:
        who |= Q(role=User.Roles.OWNER)
    if inventory:
        who |= Q(role=User.Roles.INVENTORY)
    users = User.objects.filter(is_active=True).filter(who)
    if exclude is not None and getattr(exclude, "pk", None):
        users = users.exclude(pk=exclude.pk)
    return list(users)


def _is_admin(user):
    return user.is_superuser or user.role == user.Roles.ADMIN


def notify_admins(
    *, category, title, message="", url="", level=Level.INFO, dedupe_key="", exclude=None,
    owners=True, admin_only_url=False, inventory=False,
):
    """Send one notification to every Administrator and Owner. With a
    dedupe_key, anyone who has ever received that key (read or not) is
    skipped. admin_only_url: the link is an Administrator page, so Owners get
    the notification without it (it opens the notification list instead)."""
    recipients = admin_recipients(exclude=exclude, owners=owners, inventory=inventory)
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
                message=message, url="" if admin_only_url and not _is_admin(user) else url[:300],
                dedupe_key=dedupe_key,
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
            inventory=True,
        )
    elif 0 < after <= product.reorder_level < before:
        notify_admins(
            category=Category.STOCK,
            level=Level.WARNING,
            title=f"Low stock: {product.name}",
            message=f"{product.sku} is down to {after} unit(s) — at or below its reorder level of {product.reorder_level}.",
            url=url,
            dedupe_key=f"low_stock:{product.pk}:{today}",
            inventory=True,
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
            inventory=True,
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
            inventory=True,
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


def product_prices_changed(product, user, changes):
    """changes: [(field label, old, new), ...] for the product's price fields."""
    selling = next((c for c in changes if c[0] == "Selling price"), None)
    level = Level.WARNING if selling or any(c[0] == "Discounted price" for c in changes) else Level.INFO
    def show(value):
        return _peso(value) if value not in (None, "") else "none"
    details = "; ".join(f"{label} {show(old)} → {show(new)}" for label, old, new in changes)
    notify_admins(
        category=Category.PRICE,
        level=level,
        title=f"Price changed: {product.name}",
        message=f"{_actor_name(user)} changed {product.name} (SKU {product.sku}): {details}."
        + (" Old shelf labels now show the wrong price — reprint them." if selling else ""),
        url=reverse("inventory:product_detail", args=[product.pk]),
        exclude=user,
    )


# ---------- Sales events ----------


def sale_completed(sale, label_mismatches=()):
    """One notification per sale. label_mismatches: [(product, label price,
    current price)] for scanned labels the cashier sold despite a different
    printed price."""
    items = list(sale.items.all())
    shown = ", ".join(f"{i.quantity}× {i.product_name}" for i in items[:3])
    if len(items) > 3:
        shown += f" and {len(items) - 3} more"
    payment = sale.get_payment_method_display()
    if sale.payment_reference:
        payment += f" (ref {sale.payment_reference})"
    parts = [f"{sale.cashier_name or 'A cashier'} sold {shown} for {_peso(sale.total)} — {payment}."]
    if sale.customer_name:
        parts.append(f"Customer: {sale.customer_name}.")
    if sale.payment_method == sale.PaymentMethod.CREDIT:
        parts.append(f"Charged to store credit — {sale.customer_name} now owes {_peso(sale.credit_balance_after or 0)}.")
    level = Level.SUCCESS
    title = f"Sale {sale.receipt_number}: {_peso(sale.total)}"
    if sale.payment_method == sale.PaymentMethod.CREDIT:
        level = Level.WARNING
        title += " (on credit)"
    if sale.discount_amount:
        parts.append(
            f"{sale.discount_label}: −{_peso(sale.discount_amount)}"
            + (f' — reason: "{sale.discount_reason}"' if sale.discount_reason else "")
            + "."
        )
        if sale.discount_type == sale.DiscountType.MANUAL:
            level = Level.WARNING
            title += " (manual discount)"
    if label_mismatches:
        level = Level.WARNING
        title += " (label price mismatch)"
        parts.append(
            "Sold despite old label price: "
            + "; ".join(f"{p.name} label {_peso(old)} vs now {_peso(new)}" for p, old, new in label_mismatches)
            + "."
        )
    notify_admins(
        category=Category.SALE,
        level=level,
        title=title,
        message=" ".join(parts),
        url=reverse("sales:receipt", args=[sale.pk]),
        exclude=sale.cashier,
    )


def sale_returned(ret):
    """Void, return or exchange: tell the Owner / Administrators what came back
    and how much money moved."""
    sale = ret.sale
    back = [i for i in ret.items.all() if not i.is_replacement]
    given = [i for i in ret.items.all() if i.is_replacement]
    who = ret.processed_by_name or "A cashier"
    parts = []
    if ret.kind == ret.Kind.VOID:
        title = f"Sale {sale.receipt_number} voided: {_peso(sale.total)}"
        parts.append(f"{who} voided receipt {sale.receipt_number} ({_peso(sale.total)}, {sale.get_payment_method_display()}).")
    else:
        title = f"{ret.get_kind_display()} {ret.number} on {sale.receipt_number}"
        shown = ", ".join(f"{i.quantity}× {i.product_name}{'' if i.restocked else ' (damaged)'}" for i in back[:3])
        parts.append(f"{who} took back {shown} worth {_peso(ret.returned_total)}.")
        if given:
            parts.append("Gave in exchange: " + ", ".join(f"{i.quantity}× {i.product_name}" for i in given[:3]) + f" ({_peso(ret.replacement_total)}).")
    if ret.refund_amount:
        method = dict(ret._meta.get_field("refund_method").choices).get(ret.refund_method, ret.refund_method)
        parts.append(f"Refunded {_peso(ret.refund_amount)} — {method}.")
    if ret.collected_amount:
        method = dict(ret._meta.get_field("collected_method").choices).get(ret.collected_method, ret.collected_method)
        parts.append(f"Customer paid {_peso(ret.collected_amount)} more — {method}.")
    parts.append(f'Reason: "{ret.reason}".')
    notify_admins(
        category=Category.SALE,
        level=Level.WARNING,
        title=title,
        message=" ".join(parts),
        url=reverse("sales:return_detail", args=[ret.pk]),
        exclude=ret.processed_by,
    )


# ---------- User events ----------


def customer_vip_changed(customer, actor, old_vip, old_percent):
    """VIP status or VIP discount of a customer changed."""
    if customer.is_vip:
        title = f"VIP discount set: {customer.name}"
        before = f" (was {old_percent:g}%)" if old_vip else " (was not VIP)"
        message = f"{_actor_name(actor)} set {customer.name} as VIP with {customer.discount_percent:g}% off{before}."
    else:
        title = f"VIP removed: {customer.name}"
        message = f"{_actor_name(actor)} removed VIP status ({old_percent:g}% off) from {customer.name}."
    notify_admins(
        category=Category.USER,
        level=Level.WARNING,
        title=title,
        message=message,
        url=reverse("sales:customer_log", args=[customer.pk]),
        exclude=actor,
    )


def credit_payment_received(payment):
    customer = payment.customer
    ref = f" (ref {payment.reference})" if payment.reference else ""
    notify_admins(
        category=Category.CUSTOMER,
        level=Level.SUCCESS,
        title=f"Credit payment: {customer.name} paid {_peso(payment.amount)}",
        message=(
            f"{payment.received_by_name or 'Staff'} received {_peso(payment.amount)} by "
            f"{payment.get_method_display()}{ref}. {customer.name} now owes {_peso(payment.balance_after)}."
        ),
        url=reverse("sales:customer_log", args=[customer.pk]),
        exclude=payment.received_by,
    )


def customer_credit_changed(customer, actor, old_limit):
    notify_admins(
        category=Category.CUSTOMER,
        level=Level.WARNING,
        title=f"Credit limit {'set' if customer.credit_limit else 'removed'}: {customer.name}",
        message=(
            f"{_actor_name(actor)} changed {customer.name}'s credit limit from {_peso(old_limit)} to "
            f"{_peso(customer.credit_limit)}. Currently owes {_peso(customer.credit_balance)}."
        ),
        url=reverse("sales:customer_log", args=[customer.pk]),
        exclude=actor,
    )


def credit_limit_requested(request):
    """To everyone who can approve credit limits: Administrators plus the
    roles with the "Set credit limits" permission (Owner and Accounting by
    default)."""
    from apps.accounts.models import RolePermission, User

    roles = RolePermission.objects.filter(permission="customers_credit").values_list("role", flat=True)
    users = User.objects.filter(is_active=True).filter(
        Q(role__in=list(roles)) | Q(role=User.Roles.ADMIN) | Q(is_superuser=True)
    )
    if request.requested_by_id:
        users = users.exclude(pk=request.requested_by_id)
    customer = request.customer
    Notification.objects.bulk_create(
        [
            Notification(
                recipient=user, category=Category.CUSTOMER, level=Level.WARNING,
                title=f"Credit limit request: {customer.name}"[:150],
                message=(
                    f"{request.requested_by_name or 'A cashier'} asked for a credit limit of "
                    f"{_peso(request.requested_limit)} (now {_peso(request.current_limit)}). Reason: {request.reason}"
                ),
                url=reverse("sales:credit_requests") + "?status=PENDING",
            )
            for user in users
        ]
    )


def customer_registered(customer, actor):
    vip = f" as VIP ({customer.discount_percent:g}% off)" if customer.is_vip else ""
    notify_admins(
        category=Category.CUSTOMER,
        title=f"New customer: {customer.name}",
        message=f"{_actor_name(actor)} registered {customer.name}{vip}"
        + (f" — {customer.phone}." if customer.phone else "."),
        url=reverse("sales:customer_log", args=[customer.pk]),
        exclude=actor,
    )


def role_permissions_changed(actor, added, removed):
    """added / removed: sets of (role, permission) pairs."""
    from apps.accounts.models import RolePermission, User

    roles = dict(User.Roles.choices)
    perms = dict(RolePermission.Permission.choices)

    def describe(pairs):
        return "; ".join(sorted(f"{roles[r]}: {perms[p]}" for r, p in pairs))

    parts = []
    if added:
        parts.append(f"Granted — {describe(added)}.")
    if removed:
        parts.append(f"Removed — {describe(removed)}.")
    notify_admins(
        category=Category.USER,
        level=Level.WARNING,
        title="Role permissions changed",
        message=f"{_actor_name(actor)} changed role permissions. " + " ".join(parts),
        url=reverse("accounts:role_permissions"),
        admin_only_url=True,
        exclude=actor,
    )


def user_changed(target, actor, action):
    """action: "created", "updated", "deactivated" or "reactivated"."""
    level = {"deactivated": Level.WARNING, "reactivated": Level.SUCCESS}.get(action, Level.INFO)
    notify_admins(
        category=Category.USER,
        level=level,
        title=f"User {action}: {target.username}",
        message=f"{_actor_name(actor)} {action} {target.get_full_name() or target.username} ({target.get_role_display()}).",
        url=reverse("accounts:user_detail", args=[target.pk]),
        admin_only_url=True,
        exclude=actor,
    )


# ---------- Accounting ----------

CREDIT_OVERDUE_DAYS = 30
PERIOD_CLOSE_GRACE_DAYS = 5


def cash_over_short(closing):
    """A cash closing over or short by more than the alert threshold."""
    word = "over" if closing.difference > 0 else "short"
    notify_admins(
        category=Category.ACCOUNTING,
        level=Level.WARNING if closing.difference > 0 else Level.DANGER,
        title=f"Cash {word} {_peso(abs(closing.difference))}: {closing.cashier_name}",
        message=(
            f"{closing.date:%b %d, %Y}: expected {_peso(closing.expected_cash)}, counted "
            f"{_peso(closing.counted_cash)}. Closed by {closing.closed_by_name or 'System'}."
        ),
        url=reverse("accounting:cash_closing_detail", args=[closing.pk]),
        dedupe_key=f"cash_over_short:{closing.pk}",
    )


def check_accounting_alerts(today=None):
    """Bills due soon or overdue, store credit unpaid past 30 days, cash
    closings over/short above the threshold, and a month left unclosed 5 days
    after it ended. Each alert has a dedupe key, so running this again sends
    nothing new."""
    from apps.accounting.models import AccountingPeriod, AccountingSettings, CashClosing, SupplierBill
    from apps.accounting.reports import receivable_items
    from apps.accounting.services import month_bounds

    today = today or timezone.localdate()
    try:
        settings_obj = AccountingSettings.load()
    except Exception:  # chart of accounts not set up yet
        return

    soon = today + datetime.timedelta(days=settings_obj.bill_due_alert_days)
    bills = SupplierBill.objects.select_related("supplier").exclude(status=SupplierBill.Status.PAID).filter(due_date__lte=soon)
    for bill in bills:
        url = reverse("accounting:bill_detail", args=[bill.pk])
        name = f"{bill.supplier.name}" + (f" {bill.bill_number}" if bill.bill_number else "")
        if bill.due_date < today:
            notify_admins(
                category=Category.ACCOUNTING, level=Level.DANGER,
                title=f"Supplier bill overdue: {name}",
                message=f"{_peso(bill.balance)} was due {bill.due_date:%b %d, %Y}.",
                url=url, dedupe_key=f"bill_overdue:{bill.pk}",
            )
        else:
            days = (bill.due_date - today).days
            notify_admins(
                category=Category.ACCOUNTING, level=Level.WARNING,
                title=f"Supplier bill due {'today' if days == 0 else f'in {days} day(s)'}: {name}",
                message=f"{_peso(bill.balance)} due {bill.due_date:%b %d, %Y}.",
                url=url, dedupe_key=f"bill_due:{bill.pk}",
            )

    for item in receivable_items(today):
        oldest = item["oldest_unpaid"]
        if oldest is None or (today - oldest["date"]).days <= CREDIT_OVERDUE_DAYS:
            continue
        customer = item["customer"]
        notify_admins(
            category=Category.ACCOUNTING, level=Level.WARNING,
            title=f"Store credit overdue: {customer.name}",
            message=(
                f"Owes {_peso(item['balance'])}; the oldest unpaid charge ({oldest['label']}) is "
                f"{(today - oldest['date']).days} days old."
            ),
            url=reverse("sales:customer_log", args=[customer.pk]),
            dedupe_key=f"credit_overdue:{customer.pk}:{oldest['key']}",
        )

    for closing in CashClosing.objects.filter(date__gte=today - datetime.timedelta(days=7)):
        if abs(closing.difference) > settings_obj.cash_over_short_alert:
            cash_over_short(closing)

    first_of_month = today.replace(day=1)
    last_month_end = first_of_month - datetime.timedelta(days=1)
    if (today - last_month_end).days >= PERIOD_CLOSE_GRACE_DAYS:
        start, end = month_bounds(last_month_end.year, last_month_end.month)
        from apps.accounting.models import JournalEntry

        closed = AccountingPeriod.objects.filter(
            year=start.year, month=start.month, status=AccountingPeriod.Status.CLOSED
        ).exists()
        has_entries = JournalEntry.objects.filter(date__gte=start, date__lte=end).exists()
        if has_entries and not closed:
            notify_admins(
                category=Category.ACCOUNTING, level=Level.WARNING,
                title=f"{start:%B %Y} is not closed yet",
                message=f"The month ended {end:%b %d, %Y}. Review the books and close the period.",
                url=reverse("accounting:period_list"),
                dedupe_key=f"period_unclosed:{start:%Y-%m}",
            )
