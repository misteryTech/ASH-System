"""Customer logs: everything that happened to a customer, newest first.

Changes to the customer record (registration, details, credit limit, VIP,
ID, active status) are stored as CustomerLog rows when the customer form is
saved. Purchases and credit payments are read straight from Sale and
CreditPayment, so they are never copied and never out of step."""

import datetime
import os
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from .models import CreditPayment, Customer, CustomerLog, Sale

DEMO_RECEIPT_PREFIX = "DEMO-"
DEMO_NOTE = "[DEMO]"

# (field, label) of the customer fields whose changes are logged.
TRACKED = (
    ("name", "Name"),
    ("phone", "Phone"),
    ("email", "Email"),
    ("address", "Address"),
    ("notes", "Notes"),
    ("is_vip", "VIP"),
    ("discount_percent", "VIP discount"),
    ("id_type", "ID type"),
    ("id_number", "ID number"),
    ("id_photo", "ID photo"),
    ("credit_limit", "Credit limit"),
    ("is_active", "Active"),
)
LABELS = dict(TRACKED)

KINDS = (
    ("profile", "Profile changes"),
    ("credit_sale", "Credit purchases"),
    ("purchase", "Other purchases"),
    ("payment", "Credit payments"),
)
KIND_VALUES = {value for value, _ in KINDS}


def peso(value):
    return f"₱{Decimal(value):,.2f}"


def percent(value):
    return f"{Decimal(str(value)).normalize():f}%"


def _show(customer, field):
    value = getattr(customer, field)
    if field == "id_type":
        return customer.get_id_type_display() if value else "—"
    if field == "id_photo":
        return os.path.basename(value.name) if value else "None"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if field == "credit_limit":
        return peso(value or 0)
    if field == "discount_percent":
        return percent(value or 0)
    text = " ".join(str(value or "").split())
    return (text[:77] + "...") if len(text) > 80 else (text or "—")


def snapshot(customer):
    """The logged fields as text, taken before the form changes them."""
    return {field: _show(customer, field) for field, _ in TRACKED} if customer else None


def _user_name(user):
    return (user.get_full_name() or user.username) if user else ""


def _registered_text(customer):
    bits = []
    if customer.credit_limit:
        bits.append(f"credit limit {peso(customer.credit_limit)}")
    if customer.is_vip:
        bits.append(f"VIP {percent(customer.discount_percent)} off")
    if customer.has_id_on_file:
        bits.append(customer.get_id_type_display())
    return "Registered" + (f" with {', '.join(bits)}" if bits else "")


def _summary(customer, before, after, fields):
    """(action, description) for a set of changed fields; the most important
    change names the entry."""
    def change(field):
        return f"{LABELS[field]} {before[field]} → {after[field]}"

    if "credit_limit" in fields:
        return CustomerLog.Action.CREDIT_LIMIT, change("credit_limit"), {"credit_limit"}
    if "is_active" in fields:
        return CustomerLog.Action.STATUS, ("Reactivated" if customer.is_active else "Deactivated"), {"is_active"}
    vip_fields = fields & {"is_vip", "discount_percent"}
    if vip_fields:
        if "is_vip" in fields:
            text = f"Made VIP ({percent(customer.discount_percent)} off)" if customer.is_vip else "VIP removed"
        else:
            text = change("discount_percent")
        return CustomerLog.Action.VIP, text, vip_fields
    id_fields = fields & {"id_type", "id_number", "id_photo"}
    if id_fields:
        return CustomerLog.Action.ID, "ID details updated", id_fields
    names = ", ".join(LABELS[f].lower() for f, _ in TRACKED if f in fields)
    return CustomerLog.Action.UPDATED, f"Updated {names}", fields


def record(customer, before, user, at=None):
    """Log a saved customer form. `before` is snapshot() from before the
    save, or None for a new customer. Returns the CustomerLog, or None when
    nothing that is logged changed."""
    at = at or timezone.now()
    if before is None:
        return CustomerLog.objects.create(
            customer=customer, action=CustomerLog.Action.REGISTERED, description=_registered_text(customer),
            user=user, user_name=_user_name(user), created_at=at,
        )
    after = snapshot(customer)
    fields = {field for field, _ in TRACKED if before[field] != after[field]}
    if not fields:
        return None
    action, text, covered = _summary(customer, before, after, fields)
    others = len(fields - covered)
    if others and action != CustomerLog.Action.UPDATED:
        text += f" (+{others} other change{'s' if others > 1 else ''})"
    changes = [{"field": label, "old": before[f], "new": after[f]} for f, label in TRACKED if f in fields]
    return CustomerLog.objects.create(
        customer=customer, action=action, description=text[:255], changes=changes,
        user=user, user_name=_user_name(user), created_at=at,
    )


# ---------------------------------------------------------------- reading


BADGES = {
    CustomerLog.Action.REGISTERED: "primary",
    CustomerLog.Action.CREDIT_LIMIT: "warning text-dark",
    CustomerLog.Action.VIP: "warning text-dark",
    CustomerLog.Action.ID: "secondary",
    CustomerLog.Action.STATUS: "dark",
    CustomerLog.Action.UPDATED: "secondary",
}


def _window(qs, field, date_from, date_to):
    tz = timezone.get_current_timezone()
    if date_from:
        qs = qs.filter(**{f"{field}__gte": timezone.make_aware(datetime.datetime.combine(date_from, datetime.time.min), tz)})
    if date_to:
        end = date_to + datetime.timedelta(days=1)
        qs = qs.filter(**{f"{field}__lt": timezone.make_aware(datetime.datetime.combine(end, datetime.time.min), tz)})
    return qs


def _match(query, prefix="customer__"):
    return Q(**{f"{prefix}name__icontains": query}) | Q(**{f"{prefix}phone__icontains": query})


def events(*, customer=None, kind="", date_from=None, date_to=None, query=""):
    """Every logged event, newest first. Each is a dict with at, kind,
    label, badge, customer, text, changes, amount, sign, balance, by and
    sale (for a receipt link)."""
    rows = []

    def scoped(qs, field="created_at", prefix="customer__"):
        if customer is not None:
            qs = qs.filter(**{(prefix + "pk") if prefix else "pk": customer.pk})
        if query:
            qs = qs.filter(_match(query, prefix))
        return _window(qs, field, date_from, date_to)

    if kind in ("", "profile"):
        for log in scoped(CustomerLog.objects.select_related("customer")):
            rows.append({
                "at": log.created_at, "kind": "profile", "label": log.get_action_display(),
                "badge": BADGES.get(log.action, "secondary"), "customer": log.customer, "text": log.description,
                "changes": log.changes, "amount": None, "sign": "", "balance": None, "by": log.user_name, "sale": None,
            })
        # Customers registered before logging began have no REGISTERED row.
        older = scoped(Customer.objects.select_related("created_by"), prefix="").exclude(
            logs__action=CustomerLog.Action.REGISTERED
        )
        for c in older:
            rows.append({
                "at": c.created_at, "kind": "profile", "label": "Registered", "badge": "primary", "customer": c,
                "text": "Registered", "changes": [], "amount": None, "sign": "", "balance": None,
                "by": _user_name(c.created_by), "sale": None,
            })

    if kind in ("", "credit_sale", "purchase"):
        sales = scoped(Sale.objects.filter(customer__isnull=False).select_related("customer"))
        if kind == "credit_sale":
            sales = sales.filter(payment_method=Sale.PaymentMethod.CREDIT)
        elif kind == "purchase":
            sales = sales.exclude(payment_method=Sale.PaymentMethod.CREDIT)
        for s in sales:
            on_credit = s.payment_method == Sale.PaymentMethod.CREDIT
            text = f"Bought {s.item_count} item{'s' if s.item_count != 1 else ''}"
            text += " on credit" if on_credit else f" · paid by {s.get_payment_method_display()}"
            if s.discount_amount:
                text += f" · {peso(s.discount_amount)} discount"
            rows.append({
                "at": s.created_at, "kind": "credit_sale" if on_credit else "purchase",
                "label": "Credit purchase" if on_credit else "Purchase", "badge": "info text-dark" if on_credit else "light text-dark border",
                "customer": s.customer, "text": text, "changes": [], "amount": s.total, "sign": "+" if on_credit else "",
                "balance": s.credit_balance_after if on_credit else None, "by": s.cashier_name, "sale": s,
            })

    if kind in ("", "payment"):
        for p in scoped(CreditPayment.objects.select_related("customer")):
            text = f"Paid by {p.get_method_display()}"
            if p.reference:
                text += f" · ref {p.reference}"
            if p.notes:
                text += f" · {p.notes}"
            rows.append({
                "at": p.created_at, "kind": "payment", "label": "Payment", "badge": "success", "customer": p.customer,
                "text": text, "changes": [], "amount": p.amount, "sign": "−", "balance": p.balance_after,
                "by": p.received_by_name, "sale": None,
            })

    rows.sort(key=lambda row: row["at"], reverse=True)
    return rows


def export_report(rows, title, period_label, with_customer=True):
    """The rows as a report dict for accounting.exports (CSV / Excel)."""
    headers = ["Date", "Time"] + (["Customer"] if with_customer else []) + ["Event", "Details", "Amount", "Balance after", "By"]
    out = []
    for row in rows:
        local = timezone.localtime(row["at"])
        details = row["text"]
        if row["changes"]:
            details += " — " + "; ".join(f"{c['field']}: {c['old']} → {c['new']}" for c in row["changes"])
        if row["sale"] is not None and row["sale"].receipt_number:
            details += f" (receipt {row['sale'].receipt_number})"
        amount = row["amount"]
        if amount is not None and row["sign"] == "−":
            amount = -amount
        out.append(
            [local.date(), local.strftime("%H:%M")] + ([row["customer"].name] if with_customer else [])
            + [row["label"], details, amount, row["balance"], row["by"]]
        )
    return {"title": title, "period_label": period_label, "headers": headers, "rows": out, "totals": None}
