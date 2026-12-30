"""FIFO stock service — the only code allowed to change stock quantities.

Rules:
- Each delivery is a StockBatch. Stock leaves the oldest batch first:
  oldest date_received, then created_at, then id (a backdated delivery
  therefore counts as older).
- Product.quantity_on_hand always equals the sum of its batches'
  quantity_remaining. It is recomputed inside the same transaction after
  every change and never edited directly.
- Every function runs inside transaction.atomic() and locks the product row
  (and the batches it touches) with select_for_update, so concurrent
  requests cannot double-spend a batch. If anything fails, nothing changes.
- Every receipt and consumption is written to the existing
  InventoryActivityLog via services.record_activity().
- Every receipt, and every consumption that is not a sale, is posted to the
  books (apps.accounting.services) in the same transaction. Sales are posted
  by sales.services.create_sale, which knows the selling price.

Views call these functions and never change quantities themselves. The POS
can later call consume_stock_fifo(product, qty, MovementType.SALE, reference=<receipt no>).
"""

import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from django.conf import settings

from apps.accounting import services as accounting
from apps.accounting.models import AccountingError
from apps.notifications import services as notify

from .models import BatchConsumption, InventoryActivityLog, Product, StockBatch
from .services import record_activity

MovementType = BatchConsumption.MovementType

FIFO_ORDER = ("date_received", "created_at", "id")

# Existing activity-log action type recorded for each movement type.
MOVEMENT_ACTIONS = {
    MovementType.SALE: InventoryActivityLog.Action.STOCK_DEDUCTED,
    MovementType.ADJUSTMENT: InventoryActivityLog.Action.STOCK_ADJUSTED,
    MovementType.DAMAGED: InventoryActivityLog.Action.STOCK_DAMAGED,
    MovementType.EXPIRED: InventoryActivityLog.Action.STOCK_EXPIRED,
    MovementType.RETURN_TO_SUPPLIER: InventoryActivityLog.Action.STOCK_RETURNED,
}

# Movement types allowed to target one specific batch instead of FIFO order.
BATCH_SPECIFIC_MOVEMENTS = {MovementType.DAMAGED, MovementType.EXPIRED, MovementType.RETURN_TO_SUPPLIER}


class InsufficientStock(Exception):
    """Raised when a consumption asks for more units than are available.
    Nothing has been changed when this is raised."""

    def __init__(self, product, requested, available):
        self.product = product
        self.requested = requested
        self.available = available
        super().__init__(
            f"Insufficient stock for {product.sku}: requested {requested}, available {available}."
        )


# ---------- helpers ----------


def margin_error(selling_price, unit_cost):
    """Error text when the selling price leaves no margin over unit_cost
    (selling price at or below cost), else None. Used by the Receive Stock
    form and receive_stock() so a loss-making delivery can't be saved."""
    if unit_cost is None or selling_price is None:
        return None
    if selling_price <= unit_cost:
        return (
            f"The selling price (₱{selling_price:,.2f}) leaves no margin over this unit cost "
            f"(₱{unit_cost:,.2f}). Raise the product's selling price first, then receive the stock."
        )
    return None


def _lock_product(product):
    return Product.all_objects.select_for_update().get(pk=product.pk)


def _recompute_on_hand(locked_product):
    """Set quantity_on_hand to the sum of the batches' remaining quantity."""
    total = locked_product.batches.aggregate(total=Sum("quantity_remaining"))["total"] or 0
    if locked_product.quantity_on_hand != total:
        locked_product.quantity_on_hand = total
        locked_product.save(update_fields=["quantity_on_hand", "updated_at"])
    return total


def _next_batch_number(prefix, on_date):
    """Next number like PREFIX-YYYYMMDD-000001; the sequence restarts each day."""
    stem = f"{prefix}-{on_date:%Y%m%d}-"
    last = (
        StockBatch.objects.filter(batch_number__startswith=stem)
        .order_by("-batch_number")
        .values_list("batch_number", flat=True)
        .first()
    )
    sequence = int(last.rsplit("-", 1)[1]) + 1 if last else 1
    return f"{stem}{sequence:06d}"


def _create_batch_with_number(prefix, number_date, attempts=5, **fields):
    """Create a batch with the next free number. Retries if another request
    took the same number first (the unique constraint rejects duplicates)."""
    for attempt in range(attempts):
        try:
            with transaction.atomic():  # savepoint, so a collision doesn't break the outer transaction
                return StockBatch.objects.create(batch_number=_next_batch_number(prefix, number_date), **fields)
        except IntegrityError:
            if attempt == attempts - 1:
                raise
    raise RuntimeError("unreachable")


def _ensure_opening_balance(locked_product, user=None):
    """Safety net for the invariant: a product that has stock but no batches
    (e.g. stock that existed before FIFO) gets one opening-balance batch so
    its stock is not lost when quantity_on_hand is recomputed."""
    if locked_product.quantity_on_hand > 0 and not locked_product.batches.exists():
        received = timezone.localdate(locked_product.created_at) if locked_product.created_at else datetime.date.today()
        _create_batch_with_number(
            "OPEN",
            received,
            product=locked_product,
            quantity_received=locked_product.quantity_on_hand,
            quantity_remaining=locked_product.quantity_on_hand,
            unit_cost=locked_product.cost_price,
            date_received=received,
            is_opening_balance=True,
            received_by=user,
            remarks="Opening balance (stock on hand before FIFO tracking).",
        )


def _location_label(batch):
    return str(batch.location) if batch.location_id else ""


def _fetched_from(rows):
    """'Stock Room · Rack 1 ×2, Store · Front Shelf A ×1' (no location: 'location not set')."""
    totals = {}
    for row in rows:
        where = row.location_name or "location not set"
        totals[where] = totals.get(where, 0) + row.quantity
    return ", ".join(f"{where} ×{qty}" for where, qty in totals.items())


def _breakdown(rows):
    return ", ".join(f"{row.batch.batch_number} ×{row.quantity} @ ₱{row.unit_cost}" for row in rows)


def _log_consumption(*, locked_product, rows, movement_type, reference, remarks, before, after, user, request):
    total_cost = sum((row.total_cost for row in rows), Decimal("0.00"))
    quantity = sum(row.quantity for row in rows)
    details = [
        f"{MovementType(movement_type).label}: {quantity} unit(s), FIFO cost ₱{total_cost:,.2f}.",
        f"Batches used: {_breakdown(rows)}.",
        f"Fetched from: {_fetched_from(rows)}.",
    ]
    if reference:
        details.append(f"Reference: {reference}.")
    if remarks:
        details.append(f"Remarks: {remarks}")
    record_activity(
        user=user,
        action=MOVEMENT_ACTIONS[movement_type],
        product=locked_product,
        quantity_before=before,
        quantity_changed=-quantity,
        quantity_after=after,
        reference_type="BATCH",
        reference_id=", ".join(row.batch.batch_number for row in rows)[:100],
        remarks=" ".join(details),
        activity_date=datetime.date.today(),
        request=request,
    )
    return total_cost


def _post_loss(rows, user):
    """Book stock taken out for a reason other than a sale (sales are posted
    by the POS). AccountingError -> ValidationError, so the caller rolls back."""
    if rows and rows[0].movement_type != MovementType.SALE:
        try:
            accounting.post_stock_loss(rows, user=user)
        except AccountingError as exc:
            raise ValidationError(str(exc)) from exc


# ---------- public API ----------


def receive_stock(
    *,
    product,
    quantity,
    unit_cost,
    date_received,
    user,
    supplier=None,
    invoice_number="",
    expiry_date=None,
    remarks="",
    location=None,
    set_product_location=False,
    payment_terms=accounting.PaymentTerms.PAID,
    due_date=None,
    request=None,
):
    """Receive one delivery: creates exactly one StockBatch, recomputes stock
    on hand and logs a STOCK_ADDED activity. Returns the new batch.
    `location`: where the delivery was put away; with set_product_location
    it also becomes the product's usual location.
    `payment_terms`: PAID (paid on delivery, credits Cash on Hand) or
    ON_ACCOUNT (credits Accounts Payable and adds the batch to a supplier
    bill due on `due_date`, default 30 days after receipt)."""
    errors = {}
    if not quantity or quantity <= 0:
        errors["quantity"] = "Quantity must be greater than zero."
    if unit_cost is None or unit_cost < 0:
        errors["unit_cost"] = "Unit cost cannot be negative."
    if date_received is None:
        errors["date_received"] = "Date received is required."
    elif date_received > datetime.date.today():
        errors["date_received"] = "Date received cannot be in the future."
    if expiry_date and date_received and expiry_date < date_received:
        errors["expiry_date"] = "Expiry date cannot be before the date received."
    if errors:
        raise ValidationError(errors)

    with transaction.atomic():
        locked = _lock_product(product)
        no_margin = margin_error(locked.selling_price, unit_cost)
        if no_margin:
            raise ValidationError({"unit_cost": no_margin})
        _ensure_opening_balance(locked, user)
        before = _recompute_on_hand(locked)
        previous = locked.batches.order_by("-created_at", "-id").first()

        batch = _create_batch_with_number(
            "BATCH",
            date_received,
            product=locked,
            supplier=supplier,
            invoice_number=invoice_number or "",
            quantity_received=quantity,
            quantity_remaining=quantity,
            unit_cost=unit_cost,
            previous_unit_cost=previous.unit_cost if previous else None,
            date_received=date_received,
            expiry_date=expiry_date,
            location=location,
            remarks=remarks or "",
            received_by=user,
        )
        after = _recompute_on_hand(locked)
        if location is not None and set_product_location and locked.location_id != location.pk:
            old_location = locked.location
            locked.location = location
            locked.save(update_fields=["location", "updated_at"])
            product.location = location
            record_activity(
                user=user,
                action=InventoryActivityLog.Action.PRODUCT_UPDATED,
                product=locked,
                field_name="location",
                previous_value=str(old_location) if old_location else "",
                new_value=str(location),
                remarks=f"Set while receiving batch {batch.batch_number}.",
                request=request,
            )

        details = [f"Batch {batch.batch_number}: {quantity} unit(s) @ ₱{unit_cost:,.2f}."]
        if batch.previous_unit_cost is not None and batch.cost_change != "SAME":
            details.append(
                f"Cost {batch.cost_change.lower()} than previous delivery "
                f"(₱{batch.previous_unit_cost:,.2f} → ₱{unit_cost:,.2f})."
            )
        if supplier:
            details.append(f"Supplier: {supplier.name}.")
        if invoice_number:
            details.append(f"Invoice/DR: {invoice_number}.")
        if location is not None:
            details.append(f"Location: {location}.")
        if expiry_date:
            details.append(f"Expires: {expiry_date:%b %d, %Y}.")
        if remarks:
            details.append(f"Remarks: {remarks}")
        record_activity(
            user=user,
            action=InventoryActivityLog.Action.STOCK_ADDED,
            product=locked,
            quantity_before=before,
            quantity_changed=quantity,
            quantity_after=after,
            reference_type="BATCH",
            reference_id=batch.batch_number,
            remarks=" ".join(details),
            activity_date=date_received,
            request=request,
        )

        try:
            accounting.post_stock_receipt(batch, payment_terms=payment_terms, due_date=due_date, user=user)
        except AccountingError as exc:
            raise ValidationError({"payment_terms": str(exc)}) from exc

        notify.stock_received(batch, user)
        notify.cost_alerts_for_batch(batch, settings.LOW_MARGIN_PERCENT)
        if batch.expiry_date:
            notify.check_expiring_batches()

    product.quantity_on_hand = after
    return batch


def consume_stock_fifo(product, quantity, movement_type, reference="", *, user=None, remarks="", request=None):
    """Take `quantity` units of `product`, oldest batch first, splitting across
    batches as needed. Writes one BatchConsumption row per batch touched and
    returns the total FIFO cost (Decimal). Raises InsufficientStock — with
    nothing changed — if there isn't enough stock."""
    if movement_type not in MOVEMENT_ACTIONS:
        raise ValueError(f"Unknown movement type: {movement_type!r}")
    if not quantity or quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")

    with transaction.atomic():
        locked = _lock_product(product)
        _ensure_opening_balance(locked, user)
        before = _recompute_on_hand(locked)

        batches = list(
            locked.batches.select_for_update().filter(quantity_remaining__gt=0).order_by(*FIFO_ORDER)
        )
        available = sum(b.quantity_remaining for b in batches)
        if quantity > available:
            raise InsufficientStock(locked, quantity, available)

        rows = []
        still_needed = quantity
        for batch in batches:
            if still_needed == 0:
                break
            take = min(batch.quantity_remaining, still_needed)
            batch.quantity_remaining -= take
            batch.save(update_fields=["quantity_remaining"])
            rows.append(
                BatchConsumption.objects.create(
                    batch=batch,
                    product=locked,
                    quantity=take,
                    unit_cost=batch.unit_cost,
                    movement_type=movement_type,
                    reference=reference or "",
                    remarks=remarks or "",
                    location_name=_location_label(batch),
                    created_by=user,
                )
            )
            still_needed -= take

        after = _recompute_on_hand(locked)
        total_cost = _log_consumption(
            locked_product=locked, rows=rows, movement_type=movement_type, reference=reference,
            remarks=remarks, before=before, after=after, user=user, request=request,
        )
        _post_loss(rows, user)
        notify.stock_level_changed(locked, before, after)

    product.quantity_on_hand = after
    return total_cost


def consume_from_batch(batch, quantity, movement_type, reference="", *, user=None, remarks="", request=None):
    """Take `quantity` units from one specific batch (damaged, expired or
    return-to-supplier stock). Returns the cost (Decimal). Raises
    InsufficientStock — with nothing changed — if the batch has too few units."""
    if movement_type not in BATCH_SPECIFIC_MOVEMENTS:
        raise ValueError(
            "consume_from_batch is only for damaged, expired or return-to-supplier stock; "
            "use consume_stock_fifo for sales and adjustments."
        )
    if not quantity or quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")

    with transaction.atomic():
        locked = _lock_product(batch.product)
        before = _recompute_on_hand(locked)
        locked_batch = StockBatch.objects.select_for_update().get(pk=batch.pk)
        if quantity > locked_batch.quantity_remaining:
            raise InsufficientStock(locked, quantity, locked_batch.quantity_remaining)

        locked_batch.quantity_remaining -= quantity
        locked_batch.save(update_fields=["quantity_remaining"])
        row = BatchConsumption.objects.create(
            batch=locked_batch,
            product=locked,
            quantity=quantity,
            unit_cost=locked_batch.unit_cost,
            movement_type=movement_type,
            reference=reference or "",
            remarks=remarks or "",
            location_name=_location_label(locked_batch),
            created_by=user,
        )
        after = _recompute_on_hand(locked)
        cost = _log_consumption(
            locked_product=locked, rows=[row], movement_type=movement_type, reference=reference,
            remarks=remarks, before=before, after=after, user=user, request=request,
        )
        _post_loss([row], user)
        notify.stock_level_changed(locked, before, after)

    batch.quantity_remaining = locked_batch.quantity_remaining
    batch.product.quantity_on_hand = after
    return cost


def return_sold_stock(product, quantity, sale_reference, *, restock=True, user=None, remarks="", request=None):
    """A customer brings back `quantity` units sold under `sale_reference` (the
    receipt number). The units go back into the batches they were sold from
    (newest sale rows first), so stock and FIFO cost stay exact. With
    restock=False (damaged) nothing goes back on the shelf; the cost is
    still returned so the books can move it to Inventory Loss.

    Returns the FIFO cost of the returned units. Raises ValueError if more
    units are returned than were sold under that reference. The books are
    posted by the caller (sales.returns), which knows the refund."""
    if not quantity or quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")
    with transaction.atomic():
        locked = _lock_product(product)
        before = _recompute_on_hand(locked)
        rows = list(
            BatchConsumption.objects.select_for_update()
            .select_related("batch")
            .filter(product=locked, movement_type=MovementType.SALE, reference=sale_reference)
            .order_by("-created_at", "-id")
        )
        if sum(r.quantity - r.quantity_returned for r in rows) < quantity:
            raise ValueError(f"Only {sum(r.quantity - r.quantity_returned for r in rows)} unit(s) of {locked.name} can be returned.")

        left, cost, used = quantity, Decimal("0.00"), []
        for row in rows:
            if not left:
                break
            take = min(left, row.quantity - row.quantity_returned)
            if take <= 0:
                continue
            row.quantity_returned += take
            row.save(update_fields=["quantity_returned"])
            if restock:
                batch = StockBatch.objects.select_for_update().get(pk=row.batch_id)
                batch.quantity_remaining += take
                batch.save(update_fields=["quantity_remaining"])
            cost += row.unit_cost * take
            used.append(f"{row.batch.batch_number} ×{take}")
            left -= take
        after = _recompute_on_hand(locked)

        what = "put back in stock" if restock else "damaged, not put back in stock"
        details = [f"Customer return ({sale_reference}): {quantity} unit(s), {what}.", f"Batches: {', '.join(used)}."]
        if remarks:
            details.append(f"Remarks: {remarks}")
        record_activity(
            user=user,
            action=InventoryActivityLog.Action.CUSTOMER_RETURN,
            product=locked,
            quantity_before=before,
            quantity_changed=quantity if restock else 0,
            quantity_after=after,
            reference_type="SALE",
            reference_id=sale_reference[:100],
            remarks=" ".join(details),
            activity_date=datetime.date.today(),
            request=request,
        )
        if restock:
            notify.stock_level_changed(locked, before, after)

    product.quantity_on_hand = after
    return cost.quantize(Decimal("0.01"))
