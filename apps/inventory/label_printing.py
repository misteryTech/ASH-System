"""Batch label printing rules.

Labels are printed per batch, never for a product as a whole:

- A batch prints at most one label per unit received (StockBatch.labels_printed
  counts them), so stickers can't be printed again and again.
- The selling price is fixed on the batch at its first print (label_price), and
  every later label of that batch prints the same price. Old stock keeps
  matching its old stickers; a new delivery gets today's price.
- Printing is done only from the batch's own page (its Labels window).
- A reprint (damaged stickers) or relabel at today's price needs the
  "Reprint batch labels" permission and a reason. It is limited to the units
  still in stock and logged as "Labels Reprinted".
"""

from django.db import transaction

from .models import InventoryActivityLog, StockBatch
from .services import record_activity
from .utils import Label

MAX_LABELS_PER_PRINT = 500


class LabelPrintError(Exception):
    pass


def _parse_qty(value):
    try:
        qty = int(str(value).strip())
    except (TypeError, ValueError):
        raise LabelPrintError("Enter how many labels to print.")
    if qty < 1:
        raise LabelPrintError("Enter how many labels to print.")
    if qty > MAX_LABELS_PER_PRINT:
        raise LabelPrintError(f"Print at most {MAX_LABELS_PER_PRINT} labels at a time.")
    return qty


def _check_allowance(batch, qty):
    if batch.labels_available == 0:
        raise LabelPrintError(
            f"Batch {batch.batch_number} has already printed all {batch.quantity_received} of its labels "
            "(one per unit received). A reprint needs the Owner or an Administrator."
        )
    if qty > batch.labels_available:
        raise LabelPrintError(
            f"Batch {batch.batch_number} can print only {batch.labels_available} more label(s) "
            f"({batch.labels_printed} of {batch.quantity_received} already printed)."
        )


def _fix_price(batch):
    if batch.label_price is None:
        batch.label_price = batch.product.selling_price


def _log_print(batch, qty, user, request):
    record_activity(
        user=user,
        action=InventoryActivityLog.Action.BARCODE_PRINTED,
        product=batch.product,
        quantity_changed=qty,
        reference_type="BATCH",
        reference_id=batch.batch_number,
        new_value=f"{batch.label_price:.2f}",
        remarks=(
            f"Printed {qty} label(s) for batch {batch.batch_number} at ₱{batch.label_price:,.2f} "
            f"(cost code {batch.cost_code}); {batch.labels_printed} of {batch.quantity_received} "
            f"printed."
        ),
        request=request,
    )


def print_batch_labels(batch_id, qty, *, user, request=None):
    """Normal print. Returns the list of Labels; raises LabelPrintError."""
    qty = _parse_qty(qty)
    with transaction.atomic():
        batch = StockBatch.objects.select_for_update().select_related("product", "product__brand").get(pk=batch_id)
        _check_allowance(batch, qty)
        _fix_price(batch)
        batch.labels_printed += qty
        batch.save(update_fields=["label_price", "labels_printed"])
        _log_print(batch, qty, user, request)
    return [Label(batch.product, batch)] * qty


def reprint_batch_labels(batch_id, qty, *, reason, use_current_price=False, user, request=None):
    """Reprint (damaged stickers) or relabel at today's price. The caller checks
    the LABELS_REPRINT permission. Limited to the units still in stock."""
    qty = _parse_qty(qty)
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise LabelPrintError("Give a reason for the reprint (for example: stickers damaged, price changed).")
    with transaction.atomic():
        batch = StockBatch.objects.select_for_update().select_related("product", "product__brand").get(pk=batch_id)
        if batch.quantity_remaining == 0:
            raise LabelPrintError(f"Batch {batch.batch_number} has no stock left to label.")
        if qty > batch.quantity_remaining:
            raise LabelPrintError(
                f"Batch {batch.batch_number} has only {batch.quantity_remaining} unit(s) in stock; "
                f"reprint at most {batch.quantity_remaining} label(s)."
            )
        old_price = batch.label_price
        if use_current_price or batch.label_price is None:
            batch.label_price = batch.product.selling_price
        batch.save(update_fields=["label_price"])
        if old_price is not None and old_price != batch.label_price:
            what = f"relabelled at ₱{batch.label_price:,.2f} (was ₱{old_price:,.2f})"
        else:
            what = f"reprinted at ₱{batch.label_price:,.2f}"
        record_activity(
            user=user,
            action=InventoryActivityLog.Action.LABELS_REPRINTED,
            product=batch.product,
            quantity_changed=qty,
            reference_type="BATCH",
            reference_id=batch.batch_number,
            previous_value=f"{old_price:.2f}" if old_price is not None else "",
            new_value=f"{batch.label_price:.2f}",
            remarks=f"{qty} label(s) for batch {batch.batch_number} {what}. Reason: {reason}",
            request=request,
        )
    return [Label(batch.product, batch)] * qty


def label_history(batch):
    """Everything the batch's Labels window shows: totals and each print,
    reprint and relabel (newest first)."""
    from decimal import Decimal, InvalidOperation

    logs = (
        InventoryActivityLog.objects.filter(
            action__in=[InventoryActivityLog.Action.BARCODE_PRINTED, InventoryActivityLog.Action.LABELS_REPRINTED],
            reference_type="BATCH",
            reference_id=batch.batch_number,
        )
        .select_related("user")
        .order_by("-created_at", "-id")
    )

    def money(value):
        try:
            return Decimal(value) if value else None
        except InvalidOperation:
            return None

    entries = []
    reprinted = relabelled = reprint_count = 0
    for log in logs:
        qty = log.quantity_changed or 0
        price = money(log.new_value)
        if log.action == InventoryActivityLog.Action.LABELS_REPRINTED:
            reprint_count += 1
            old = money(log.previous_value)
            if old is not None and old != price:
                kind, relabelled = "Relabel", relabelled + qty
            else:
                kind = "Reprint"
            reprinted += qty
            reason = log.remarks.partition("Reason: ")[2]
        else:
            kind, reason = "Printed", ""
        entries.append(
            {"when": log.created_at, "user": log.user, "kind": kind, "qty": qty, "price": price, "reason": reason}
        )
    return {
        "entries": entries,
        "printed": batch.labels_printed,
        "available": batch.labels_available,
        "reprinted": reprinted,          # stickers printed again (reprints + relabels)
        "relabelled": relabelled,        # of those, at a new price
        "reprint_count": reprint_count,  # how many times a reprint was done
        "total": batch.labels_printed + reprinted,
    }
