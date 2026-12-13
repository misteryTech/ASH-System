"""The only code that writes journal entries.

Other modules call these functions explicitly, inside their own
transaction, so a sale (or stock receipt, credit payment, ...) and its
journal entry are saved together or not at all:

    sales.services.create_sale            -> post_sale()
    sales.services.record_credit_payment  -> post_credit_payment()
    inventory.stock_fifo.receive_stock    -> post_stock_receipt()
    inventory.stock_fifo.consume_*        -> post_stock_loss()   (not for sales)

Rules enforced here:
- An entry is posted only when debits = credits and the total is above 0.
- Posted entries never change; reverse_entry() makes a linked reversal.
- Nothing is posted with a date inside a closed accounting period.
- (source_type, source_id, purpose) is unique, so a source is never posted
  twice; the automatic posting functions return the existing entry instead.
"""

import calendar
import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from .models import (
    DENOMINATIONS,
    Account,
    AccountingError,
    AccountingPeriod,
    AccountingSettings,
    CashClosing,
    Expense,
    JournalEntry,
    JournalLine,
    PaidFrom,
    PeriodReopenLog,
    SupplierBill,
    SupplierPayment,
)

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
Source = JournalEntry.SourceType

PAID_FROM_ACCOUNT = {
    PaidFrom.CASH: "cash_on_hand",
    PaidFrom.BANK: "cash_in_bank",
    PaidFrom.EWALLET: "ewallet_clearing",
}


def q(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def _name(user):
    if user is None:
        return ""
    return user.get_full_name() or user.username


def account_for(key, settings_obj=None):
    """The account mapped to an automatic posting (see AccountingSettings)."""
    settings_obj = settings_obj or AccountingSettings.load()
    return getattr(settings_obj, key)


# ---------------------------------------------------------------- periods


def month_bounds(year, month):
    return datetime.date(year, month, 1), datetime.date(year, month, calendar.monthrange(year, month)[1])


def period_for(date):
    start, end = month_bounds(date.year, date.month)
    period, _ = AccountingPeriod.objects.get_or_create(
        year=date.year, month=date.month, defaults={"start_date": start, "end_date": end}
    )
    return period


def closed_period_on(date):
    return AccountingPeriod.objects.filter(
        start_date__lte=date, end_date__gte=date, status=AccountingPeriod.Status.CLOSED
    ).first()


def check_period_open(date):
    period = closed_period_on(date)
    if period is not None:
        raise AccountingError(
            f"{period} is closed, so nothing can be posted on {date:%b %d, %Y}. "
            "An Administrator can reopen the period if a correction is needed."
        )


def close_period(period, user):
    today = timezone.localdate()
    if period.is_closed:
        raise AccountingError(f"{period} is already closed.")
    if period.end_date >= today:
        raise AccountingError(f"{period} has not ended yet. A month can be closed from {period.end_date + datetime.timedelta(days=1):%b %d, %Y}.")
    drafts = JournalEntry.objects.filter(
        status=JournalEntry.Status.DRAFT, date__gte=period.start_date, date__lte=period.end_date
    ).count()
    if drafts:
        raise AccountingError(f"{period} has {drafts} draft entr{'y' if drafts == 1 else 'ies'}. Post or delete them first.")
    period.status = AccountingPeriod.Status.CLOSED
    period.closed_by = user
    period.closed_at = timezone.now()
    period.save(update_fields=["status", "closed_by", "closed_at"])
    return period


def reopen_period(period, user, reason):
    reason = (reason or "").strip()
    if not period.is_closed:
        raise AccountingError(f"{period} is not closed.")
    if not reason:
        raise AccountingError("Enter the reason for reopening the period.")
    with transaction.atomic():
        period.status = AccountingPeriod.Status.OPEN
        period.closed_by = None
        period.closed_at = None
        period.save(update_fields=["status", "closed_by", "closed_at"])
        PeriodReopenLog.objects.create(period=period, reason=reason, reopened_by=user, reopened_by_name=_name(user))
    return period


# ---------------------------------------------------------------- core


def _next_entry_number(date):
    stem = f"JE-{date:%Y%m%d}-"
    last = (
        JournalEntry.objects.filter(entry_number__startswith=stem)
        .order_by("-entry_number")
        .values_list("entry_number", flat=True)
        .first()
    )
    return f"{stem}{(int(last.rsplit('-', 1)[1]) + 1) if last else 1:04d}"


def _clean_lines(lines):
    """[(account, debit, credit, memo), ...] -> validated list with Decimals."""
    cleaned = []
    for account, debit, credit, memo in lines:
        try:
            debit, credit = q(debit or 0), q(credit or 0)
        except (InvalidOperation, TypeError, ValueError):
            raise AccountingError("Every line needs a valid amount.")
        if debit < 0 or credit < 0:
            raise AccountingError("Amounts cannot be negative.")
        if debit and credit:
            raise AccountingError(f"A line for {account} has both a debit and a credit. Use two lines.")
        if not debit and not credit:
            continue  # empty line
        if not account.is_active:
            raise AccountingError(f"{account} is inactive and cannot be posted to.")
        cleaned.append((account, debit, credit, (memo or "")[:200]))
    return cleaned


def check_balanced(lines):
    debit = sum((line[1] for line in lines), ZERO)
    credit = sum((line[2] for line in lines), ZERO)
    if debit != credit:
        raise AccountingError(f"The entry does not balance: debits ₱{debit:,.2f}, credits ₱{credit:,.2f}.")
    if debit <= 0:
        raise AccountingError("The entry has no amounts.")
    return debit


def create_entry(
    *, date, description, lines, source_type=Source.MANUAL, source_id=None, purpose="main", user=None,
    post=True, reversal_of=None,
):
    """Create a journal entry (posted unless post=False) and return it."""
    lines = _clean_lines(lines)
    if post:
        check_balanced(lines)
        check_period_open(date)
    elif not lines:
        raise AccountingError("Add at least one line.")
    description = (description or "").strip()[:255] or Source(source_type).label

    with transaction.atomic():
        for attempt in range(5):
            try:
                with transaction.atomic():
                    entry = JournalEntry.objects.create(
                        entry_number=_next_entry_number(date), date=date, description=description,
                        source_type=source_type, source_id=source_id, purpose=purpose,
                        created_by=user, created_by_name=_name(user), reversal_of=reversal_of,
                    )
                break
            except IntegrityError:
                if source_id is not None and JournalEntry.objects.filter(
                    source_type=source_type, source_id=source_id, purpose=purpose
                ).exists():
                    raise AccountingError(f"This {Source(source_type).label.lower()} is already in the books.")
                if attempt == 4:
                    raise
        JournalLine.objects.bulk_create(
            [JournalLine(entry=entry, account=a, debit=d, credit=c, memo=m) for a, d, c, m in lines]
        )
        if post:
            _mark_posted(entry, user)
    return entry


def _mark_posted(entry, user):
    entry.status = JournalEntry.Status.POSTED
    entry.posted_by = user
    entry.posted_at = timezone.now()
    entry.save(update_fields=["status", "posted_by", "posted_at", "updated_at"])


def post_entry(entry, user):
    """Post a draft after checking it balances and its period is open."""
    with transaction.atomic():
        entry = JournalEntry.objects.select_for_update().get(pk=entry.pk)
        if not entry.is_draft:
            raise AccountingError(f"{entry.entry_number} is already posted.")
        lines = [(line.account, line.debit, line.credit, line.memo) for line in entry.lines.select_related("account")]
        for account, *_ in lines:
            if not account.is_active:
                raise AccountingError(f"{account} is inactive and cannot be posted to.")
        check_balanced(lines)
        check_period_open(entry.date)
        _mark_posted(entry, user)
    return entry


def replace_draft(entry, *, date, description, lines):
    """Change a draft's date, description and lines."""
    if not entry.is_draft:
        raise AccountingError(f"{entry.entry_number} is posted and cannot be changed. Reverse it instead.")
    lines = _clean_lines(lines)
    if not lines:
        raise AccountingError("Add at least one line.")
    with transaction.atomic():
        entry.date = date
        entry.description = (description or "").strip()[:255] or entry.description
        entry.save(update_fields=["date", "description", "updated_at"])
        entry.lines.all().delete()
        JournalLine.objects.bulk_create(
            [JournalLine(entry=entry, account=a, debit=d, credit=c, memo=m) for a, d, c, m in lines]
        )
    return entry


def reverse_entry(entry, user, date=None, reason=""):
    """Post a reversing entry (debits and credits swapped) and mark the
    original Reversed. Returns the reversal."""
    date = date or timezone.localdate()
    with transaction.atomic():
        entry = JournalEntry.objects.select_for_update().get(pk=entry.pk)
        if entry.status != JournalEntry.Status.POSTED:
            raise AccountingError(f"Only a posted entry can be reversed ({entry.entry_number} is {entry.get_status_display().lower()}).")
        if date < entry.date:
            raise AccountingError("A reversal cannot be dated before the entry it reverses.")
        lines = [
            (line.account, line.credit, line.debit, f"Reversal: {line.memo}"[:200])
            for line in entry.lines.select_related("account")
        ]
        check_period_open(date)
        description = f"Reversal of {entry.entry_number}" + (f": {reason.strip()}" if reason and reason.strip() else "")
        reversal = JournalEntry.objects.create(
            entry_number=_next_entry_number(date), date=date, description=description[:255],
            source_type=Source.REVERSAL, source_id=entry.pk, purpose="reversal",
            created_by=user, created_by_name=_name(user), reversal_of=entry,
        )
        JournalLine.objects.bulk_create(
            [JournalLine(entry=reversal, account=a, debit=q(d), credit=q(c), memo=m) for a, d, c, m in lines]
        )
        _mark_posted(reversal, user)
        entry.status = JournalEntry.Status.REVERSED
        entry.save(update_fields=["status", "updated_at"])
    return reversal


def existing_entry(source_type, source_id, purpose="main"):
    return JournalEntry.objects.filter(source_type=source_type, source_id=source_id, purpose=purpose).first()


# ---------------------------------------------------------------- automatic postings


def sale_payment_account(method, s):
    return {
        "CASH": s.cash_on_hand,
        "E_WALLET": s.ewallet_clearing,
        "CARD": s.card_clearing,
        "CREDIT": s.receivable_credit,
    }[method]


def vat_portion(amount, s):
    """VAT inside a VAT-inclusive amount (0 when not VAT registered)."""
    if not s.vat_registered or not s.vat_rate:
        return ZERO
    return q(amount * s.vat_rate / (Decimal("100") + s.vat_rate))


def post_sale(sale, user=None):
    """Dr payment account (total) + Dr Sales Discounts; Cr Sales Revenue
    (gross, less VAT) + Cr Output VAT. Then Dr COGS, Cr Inventory at the
    FIFO cost stored on the sale lines."""
    found = existing_entry(Source.SALE, sale.pk)
    if found:
        return found
    s = AccountingSettings.load()
    vat = vat_portion(sale.total, s)
    cost = sum((item.cost_total for item in sale.items.all()), ZERO)
    who = f" — {sale.customer_name}" if sale.customer_name else ""
    lines = [
        (sale_payment_account(sale.payment_method, s), sale.total, 0, f"{sale.get_payment_method_display()}{who}"),
        (s.sales_discounts, sale.discount_amount, 0, sale.discount_label or "Discount"),
        (s.output_vat, 0, vat, f"VAT {s.vat_rate.normalize():f}%" if vat else ""),
        (s.sales_revenue, 0, sale.subtotal - vat, f"{sale.item_count} item(s)"),
        (s.cost_of_goods_sold, cost, 0, "FIFO cost of goods sold"),
        (s.inventory, 0, cost, "FIFO cost of goods sold"),
    ]
    return create_entry(
        date=timezone.localdate(sale.created_at),
        description=f"Sale {sale.receipt_number}",
        lines=lines, source_type=Source.SALE, source_id=sale.pk, user=user or sale.cashier,
    )


def post_sale_return(ret, user=None):
    """A return or exchange (a void reverses the sale's own entry instead).

    Goods brought back: Dr Sales Returns (value less VAT) + Dr Output VAT.
    Goods given in exchange: Cr Sales Revenue (less VAT) + Cr Output VAT.
    Money: Dr the payment account for what the customer paid extra,
    Cr the refund account (cash, e-wallet, card, or store credit) for
    what they got back.
    Cost: Dr Inventory (put back on the shelf) and Dr Inventory Loss
    (damaged), Cr COGS; and Dr COGS, Cr Inventory for the exchange goods."""
    found = existing_entry(Source.SALE_RETURN, ret.pk)
    if found:
        return found
    s = AccountingSettings.load()
    returns_account = s.sales_returns or s.sales_discounts
    receipt = ret.sale.receipt_number
    vat_back = vat_portion(ret.returned_total, s)
    vat_new = vat_portion(ret.replacement_total, s)
    lines = [
        (returns_account, ret.returned_total - vat_back, 0, f"Goods returned from {receipt}"),
        (s.output_vat, vat_back, 0, "VAT on returned goods"),
        (s.output_vat, 0, vat_new, "VAT on exchange goods"),
        (s.sales_revenue, 0, ret.replacement_total - vat_new, "Exchange goods"),
        (s.inventory, ret.cost_restocked, 0, "Returned goods back in stock"),
        (s.inventory_loss, ret.cost_damaged, 0, "Returned goods damaged"),
        (s.cost_of_goods_sold, 0, ret.cost_restocked + ret.cost_damaged, "Cost of returned goods"),
        (s.cost_of_goods_sold, ret.cost_replacement, 0, "FIFO cost of exchange goods"),
        (s.inventory, 0, ret.cost_replacement, "FIFO cost of exchange goods"),
    ]
    if ret.collected_amount:
        lines.append(
            (sale_payment_account(ret.collected_method, s), ret.collected_amount, 0, "Customer paid the difference")
        )
    if ret.refund_amount:
        who = f" — {ret.sale.customer_name}" if ret.sale.customer_name else ""
        lines.append((sale_payment_account(ret.refund_method, s), 0, ret.refund_amount, f"Refund{who}"))
    return create_entry(
        date=timezone.localdate(ret.created_at),
        description=f"{ret.get_kind_display()} {ret.number} (sale {receipt})",
        lines=lines, source_type=Source.SALE_RETURN, source_id=ret.pk, user=user or ret.processed_by,
    )


def post_credit_payment(payment, user=None):
    """Dr Cash / E-wallet / Card clearing, Cr AR – Store Credit."""
    found = existing_entry(Source.CREDIT_PAYMENT, payment.pk)
    if found:
        return found
    s = AccountingSettings.load()
    debit_account = sale_payment_account(payment.method, s)
    ref = f" ref {payment.reference}" if payment.reference else ""
    return create_entry(
        date=timezone.localdate(payment.created_at),
        description=f"Credit payment — {payment.customer.name}{ref}",
        lines=[
            (debit_account, payment.amount, 0, payment.get_method_display()),
            (s.receivable_credit, 0, payment.amount, payment.customer.name),
        ],
        source_type=Source.CREDIT_PAYMENT, source_id=payment.pk, user=user or payment.received_by,
    )


class PaymentTerms:
    PAID = "PAID"
    ON_ACCOUNT = "ON_ACCOUNT"
    CHOICES = [(PAID, "Paid now (cash)"), (ON_ACCOUNT, "On account (pay the supplier later)")]


def post_stock_receipt(batch, *, payment_terms=PaymentTerms.PAID, due_date=None, user=None):
    """Dr Merchandise Inventory (quantity × unit cost); Cr Cash on Hand when
    paid on delivery, or Cr Accounts Payable when on account (the batch is
    then added to a supplier bill). Opening-balance batches and free stock
    are not posted (opening stock goes in the Opening Balances entry)."""
    if batch.is_opening_balance:
        return None
    found = existing_entry(Source.STOCK_RECEIPT, batch.pk)
    if found:
        return found
    amount = q(batch.quantity_received * batch.unit_cost)
    if amount <= 0:
        return None
    s = AccountingSettings.load()
    on_account = payment_terms == PaymentTerms.ON_ACCOUNT
    if on_account and not batch.supplier_id:
        raise AccountingError("Choose the supplier for stock received on account.")
    memo = f"{batch.quantity_received} × {batch.product.sku} @ ₱{batch.unit_cost:,.2f}"
    with transaction.atomic():
        entry = create_entry(
            date=batch.date_received,
            description=f"Stock received {batch.batch_number}" + (f" — {batch.supplier.name}" if batch.supplier_id else ""),
            lines=[
                (s.inventory, amount, 0, memo),
                (s.payable if on_account else s.cash_on_hand, 0, amount,
                 f"Invoice/DR {batch.invoice_number}" if batch.invoice_number else ""),
            ],
            source_type=Source.STOCK_RECEIPT, source_id=batch.pk, user=user or batch.received_by,
        )
        if on_account:
            _add_batch_to_bill(batch, amount, due_date, user)
    return entry


def _add_batch_to_bill(batch, amount, due_date, user):
    """Add a batch received on account to the supplier's open bill with the
    same invoice number, or to a new bill."""
    due_date = due_date or batch.date_received + datetime.timedelta(days=30)
    bill = None
    if batch.invoice_number:
        bill = (
            SupplierBill.objects.select_for_update()
            .filter(supplier_id=batch.supplier_id, bill_number=batch.invoice_number, debit_account__isnull=True)
            .exclude(status=SupplierBill.Status.PAID)
            .first()
        )
    if bill is None:
        bill = SupplierBill.objects.create(
            supplier_id=batch.supplier_id, bill_number=batch.invoice_number, bill_date=batch.date_received,
            due_date=due_date, created_by=user,
        )
    bill.amount += amount
    bill.refresh_status()
    bill.save(update_fields=["amount", "status"])
    bill.batches.add(batch)
    return bill


def post_stock_loss(rows, user=None):
    """Stock taken out for any reason but a sale (BatchConsumption rows of one
    movement): Dr Inventory Loss/Damage (or Accounts Payable for stock
    returned to the supplier), Cr Merchandise Inventory at batch cost."""
    rows = list(rows)
    if not rows or rows[0].movement_type == "SALE":
        return None
    found = existing_entry(Source.STOCK_LOSS, rows[0].pk)
    if found:
        return found
    cost = q(sum((row.unit_cost * row.quantity for row in rows), ZERO))
    if cost <= 0:
        return None
    s = AccountingSettings.load()
    first = rows[0]
    returned = first.movement_type == "RETURN_TO_SUPPLIER"
    label = first.get_movement_type_display()
    memo = ", ".join(f"{row.batch.batch_number} ×{row.quantity}" for row in rows)[:200]
    return create_entry(
        date=timezone.localdate(first.created_at),
        description=f"{label}: {sum(r.quantity for r in rows)} × {first.product.sku}" + (f" ({first.reference})" if first.reference else ""),
        lines=[
            (s.payable if returned else s.inventory_loss, cost, 0, first.remarks[:200] if first.remarks else label),
            (s.inventory, 0, cost, memo),
        ],
        source_type=Source.STOCK_LOSS, source_id=first.pk, user=user or first.created_by,
    )


# ---------------------------------------------------------------- expenses


def record_expense(*, date, account, amount, paid_from, payee, reference="", receipt_photo=None, remarks="",
                   drawer_cashier=None, user=None):
    if account.type != Account.Type.EXPENSE:
        raise AccountingError("Choose an expense account.")
    if paid_from not in PAID_FROM_ACCOUNT:
        raise AccountingError("Choose where the money came from.")
    if paid_from != PaidFrom.CASH:
        drawer_cashier = None
    amount = q(amount)
    if amount <= 0:
        raise AccountingError("The amount must be more than ₱0.00.")
    if drawer_cashier is not None and CashClosing.objects.filter(cashier=drawer_cashier, date=date).exists():
        raise AccountingError(f"{_name(drawer_cashier)}'s drawer for {date:%b %d, %Y} is already closed.")
    s = AccountingSettings.load()
    with transaction.atomic():
        expense = Expense.objects.create(
            date=date, account=account, amount=amount, paid_from=paid_from, payee=payee.strip()[:150],
            reference=(reference or "").strip()[:64], receipt_photo=receipt_photo or "", remarks=remarks or "",
            drawer_cashier=drawer_cashier, created_by=user, created_by_name=_name(user),
        )
        create_entry(
            date=date,
            description=f"Expense — {expense.payee}" + (f" (OR {expense.reference})" if expense.reference else ""),
            lines=[
                (account, amount, 0, (remarks or "")[:200]),
                (account_for(PAID_FROM_ACCOUNT[paid_from], s), 0, amount, expense.get_paid_from_display()),
            ],
            source_type=Source.EXPENSE, source_id=expense.pk, user=user,
        )
    return expense


def void_expense(expense, user, reason, date=None):
    reason = (reason or "").strip()
    if not reason:
        raise AccountingError("Enter the reason for voiding the expense.")
    with transaction.atomic():
        expense = Expense.objects.select_for_update().get(pk=expense.pk)
        if expense.status == Expense.Status.VOIDED:
            raise AccountingError("This expense is already voided.")
        entry = existing_entry(Source.EXPENSE, expense.pk)
        if entry is not None:
            reverse_entry(entry, user, date=max(date or timezone.localdate(), entry.date), reason=f"expense voided — {reason}")
        expense.status = Expense.Status.VOIDED
        expense.void_reason = reason[:200]
        expense.save(update_fields=["status", "void_reason"])
    return expense


# ---------------------------------------------------------------- payables


def create_bill(*, supplier, bill_number, bill_date, due_date, amount, debit_account, notes="", user=None):
    """A bill entered by hand (not from received stock): Dr debit_account, Cr Accounts Payable."""
    amount = q(amount)
    if amount <= 0:
        raise AccountingError("The bill amount must be more than ₱0.00.")
    if due_date < bill_date:
        raise AccountingError("The due date cannot be before the bill date.")
    if debit_account is None:
        raise AccountingError("Choose what the bill is for (the account to charge).")
    s = AccountingSettings.load()
    with transaction.atomic():
        bill = SupplierBill.objects.create(
            supplier=supplier, bill_number=(bill_number or "").strip()[:100], bill_date=bill_date, due_date=due_date,
            amount=amount, debit_account=debit_account, notes=(notes or "")[:255], created_by=user,
        )
        create_entry(
            date=bill_date,
            description=f"Supplier bill — {supplier.name}" + (f" {bill.bill_number}" if bill.bill_number else ""),
            lines=[(debit_account, amount, 0, notes[:200] if notes else ""), (s.payable, 0, amount, supplier.name)],
            source_type=Source.SUPPLIER_BILL, source_id=bill.pk, user=user,
        )
    return bill


def pay_bill(*, bill, date, amount, paid_from, reference="", user=None):
    """Dr Accounts Payable, Cr Cash / Bank / E-wallet. Partial payments allowed."""
    amount = q(amount)
    if amount <= 0:
        raise AccountingError("The payment must be more than ₱0.00.")
    if paid_from not in PAID_FROM_ACCOUNT:
        raise AccountingError("Choose where the money came from.")
    s = AccountingSettings.load()
    with transaction.atomic():
        bill = SupplierBill.objects.select_for_update().select_related("supplier").get(pk=bill.pk)
        if amount > bill.balance:
            raise AccountingError(f"Only ₱{bill.balance:,.2f} is left to pay on this bill.")
        if date < bill.bill_date:
            raise AccountingError("The payment cannot be dated before the bill.")
        payment = SupplierPayment.objects.create(
            bill=bill, date=date, amount=amount, paid_from=paid_from, reference=(reference or "").strip()[:64],
            created_by=user,
        )
        create_entry(
            date=date,
            description=f"Payment to {bill.supplier.name}" + (f" for {bill.bill_number}" if bill.bill_number else ""),
            lines=[
                (s.payable, amount, 0, bill.supplier.name),
                (account_for(PAID_FROM_ACCOUNT[paid_from], s), 0, amount,
                 f"Ref {payment.reference}" if payment.reference else payment.get_paid_from_display()),
            ],
            source_type=Source.SUPPLIER_PAYMENT, source_id=payment.pk, user=user,
        )
        bill.amount_paid += amount
        bill.refresh_status()
        bill.save(update_fields=["amount_paid", "status"])
    return payment


# ---------------------------------------------------------------- cash closing


def _day_range(date):
    start = timezone.make_aware(datetime.datetime.combine(date, datetime.time.min))
    return start, start + datetime.timedelta(days=1)


def drawer_summary(cashier, date):
    """What one cashier's drawer should hold at the end of one day."""
    from apps.sales.models import CreditPayment, Sale, SaleReturn

    start, end = _day_range(date)
    # Voided sales are gone from the drawer: their money was handed back.
    sales = Sale.objects.filter(cashier=cashier, created_at__gte=start, created_at__lt=end, voided_at__isnull=True)
    returns = SaleReturn.objects.filter(processed_by=cashier, created_at__gte=start, created_at__lt=end).exclude(
        kind=SaleReturn.Kind.VOID
    )
    payments = CreditPayment.objects.filter(received_by=cashier, created_at__gte=start, created_at__lt=end)

    def total(qs, field):
        return qs.aggregate(t=Sum(field))["t"] or ZERO

    cash_sales = total(sales.filter(payment_method="CASH"), "total")
    cash_credit = total(payments.filter(method="CASH"), "amount")
    cash_expenses = total(
        Expense.objects.filter(drawer_cashier=cashier, date=date, paid_from=PaidFrom.CASH, status=Expense.Status.POSTED),
        "amount",
    )
    def moved(method):
        """(collected on exchanges, refunded) through one payment method."""
        return (
            total(returns.filter(collected_method=method), "collected_amount"),
            total(returns.filter(refund_method=method), "refund_amount"),
        )

    cash_in, cash_out = moved("CASH")
    ewallet_in, ewallet_out = moved("E_WALLET")
    card_in, card_out = moved("CARD")
    cash_returns = cash_out - cash_in
    ewallet_sales = sales.filter(payment_method="E_WALLET")
    card_sales = sales.filter(payment_method="CARD")
    ewallet_payments = payments.filter(method="E_WALLET")
    card_payments = payments.filter(method="CARD")
    references = {
        "ewallet": [(s.receipt_number, s.payment_reference, s.total) for s in ewallet_sales]
        + [(f"Credit payment — {p.customer.name}", p.reference, p.amount) for p in ewallet_payments.select_related("customer")],
        "card": [(s.receipt_number, s.payment_reference, s.total) for s in card_sales]
        + [(f"Credit payment — {p.customer.name}", p.reference, p.amount) for p in card_payments.select_related("customer")],
    }
    return {
        "cash_sales": cash_sales,
        "cash_sales_count": sales.filter(payment_method="CASH").count(),
        "cash_credit_payments": cash_credit,
        "cash_expenses": cash_expenses,
        "cash_returns": cash_returns,
        "returns_count": returns.count(),
        "expected_cash": cash_sales + cash_credit - cash_expenses - cash_returns,
        "ewallet_total": total(ewallet_sales, "total") + total(ewallet_payments, "amount") + ewallet_in - ewallet_out,
        "ewallet_count": ewallet_sales.count() + ewallet_payments.count(),
        "card_total": total(card_sales, "total") + total(card_payments, "amount") + card_in - card_out,
        "card_count": card_sales.count() + card_payments.count(),
        "credit_sales": total(sales.filter(payment_method="CREDIT"), "total"),
        "sale_count": sales.count(),
        "references": references,
    }


def count_total(counts):
    """Sum of a denomination count {key: number}. Unknown keys are ignored."""
    total = ZERO
    for key, _, value in DENOMINATIONS:
        try:
            n = int(counts.get(key) or 0)
        except (TypeError, ValueError):
            raise AccountingError("Counts must be whole numbers.")
        if n < 0:
            raise AccountingError("Counts cannot be negative.")
        total += value * n
    return q(total)


def close_cash_drawer(*, cashier, date, counts, user, notes=""):
    """Save the day's count (locked from then on) and post any difference:
    over -> Dr Cash on Hand, Cr Cash Over/Short Income;
    short -> Dr Cash Short Expense, Cr Cash on Hand."""
    if date > timezone.localdate():
        raise AccountingError("You cannot close a day that has not happened yet.")
    clean_counts = {key: int(counts.get(key) or 0) for key, _, _ in DENOMINATIONS if int(counts.get(key) or 0)}
    counted = count_total(counts)
    s = AccountingSettings.load()
    with transaction.atomic():
        if CashClosing.objects.filter(cashier=cashier, date=date).exists():
            raise AccountingError(f"{_name(cashier)}'s drawer for {date:%b %d, %Y} is already closed.")
        summary = drawer_summary(cashier, date)
        difference = counted - summary["expected_cash"]
        try:
            with transaction.atomic():
                closing = CashClosing.objects.create(
                    cashier=cashier, cashier_name=_name(cashier), date=date,
                    cash_sales=summary["cash_sales"], cash_credit_payments=summary["cash_credit_payments"],
                    cash_expenses=summary["cash_expenses"], cash_returns=summary["cash_returns"],
                    expected_cash=summary["expected_cash"],
                    counted_cash=counted, difference=difference, denominations=clean_counts,
                    ewallet_total=summary["ewallet_total"], ewallet_count=summary["ewallet_count"],
                    card_total=summary["card_total"], card_count=summary["card_count"],
                    notes=(notes or "").strip()[:255], closed_by=user, closed_by_name=_name(user),
                )
        except IntegrityError:
            raise AccountingError(f"{_name(cashier)}'s drawer for {date:%b %d, %Y} is already closed.")
        if difference:
            label = f"Cash {'over' if difference > 0 else 'short'} — {closing.cashier_name}, {date:%b %d, %Y}"
            amount = abs(difference)
            lines = (
                [(s.cash_on_hand, amount, 0, "Counted above expected"), (s.cash_over, 0, amount, closing.cashier_name)]
                if difference > 0
                else [(s.cash_short, amount, 0, closing.cashier_name), (s.cash_on_hand, 0, amount, "Counted below expected")]
            )
            create_entry(
                date=date, description=label, lines=lines, source_type=Source.CASH_CLOSING,
                source_id=closing.pk, purpose="over_short", user=user,
            )
            if amount > s.cash_over_short_alert:
                from apps.notifications import services as notify

                notify.cash_over_short(closing)
    return closing


# ---------------------------------------------------------------- owner, transfers, opening


class OwnerTransaction:
    CAPITAL = "CAPITAL"
    DRAWINGS = "DRAWINGS"
    TRANSFER = "TRANSFER"
    CHOICES = [
        (CAPITAL, "Owner puts in capital"),
        (DRAWINGS, "Owner takes money out (drawings)"),
        (TRANSFER, "Transfer between cash and bank"),
    ]
    # Accounts money can move between.
    FUNDS = [
        ("cash_on_hand", "Cash on hand"),
        ("cash_in_bank", "Cash in bank"),
        ("ewallet_clearing", "E-wallet (GCash / Maya)"),
        ("card_clearing", "Card clearing"),
    ]


def record_owner_transaction(*, kind, date, amount, fund, to_fund=None, description="", user=None):
    amount = q(amount)
    if amount <= 0:
        raise AccountingError("The amount must be more than ₱0.00.")
    funds = dict(OwnerTransaction.FUNDS)
    if fund not in funds or (kind == OwnerTransaction.TRANSFER and to_fund not in funds):
        raise AccountingError("Choose the cash or bank account.")
    s = AccountingSettings.load()
    account = account_for(fund, s)
    if kind == OwnerTransaction.CAPITAL:
        lines = [(account, amount, 0, ""), (s.owner_capital, 0, amount, "")]
        default = f"Owner's capital into {funds[fund].lower()}"
    elif kind == OwnerTransaction.DRAWINGS:
        lines = [(s.owner_drawings, amount, 0, ""), (account, 0, amount, "")]
        default = f"Owner's drawings from {funds[fund].lower()}"
    elif kind == OwnerTransaction.TRANSFER:
        if to_fund == fund:
            raise AccountingError("Choose two different accounts for a transfer.")
        lines = [(account_for(to_fund, s), amount, 0, ""), (account, 0, amount, "")]
        default = f"Transfer: {funds[fund].lower()} → {funds[to_fund].lower()}"
    else:
        raise AccountingError("Choose the kind of transaction.")
    return create_entry(date=date, description=description.strip() or default, lines=lines, user=user)


OPENING_SOURCE_ID = 1


def opening_entry():
    return existing_entry(Source.OPENING, OPENING_SOURCE_ID)


def save_opening_balances(*, date, lines, user, post=True, description="Opening balances"):
    """The one-time Opening Balances entry (unique source OPENING #1)."""
    current = opening_entry()
    if current is not None and not current.is_draft:
        raise AccountingError("Opening balances were already posted. Correct them with a manual entry.")
    with transaction.atomic():
        if current is None:
            current = create_entry(
                date=date, description=description, lines=lines, source_type=Source.OPENING,
                source_id=OPENING_SOURCE_ID, user=user, post=False,
            )
        else:
            replace_draft(current, date=date, description=description, lines=lines)
        if post:
            post_entry(current, user)
    current.refresh_from_db()
    return current


# ---------------------------------------------------------------- balances


def account_balances(date_from=None, date_to=None, statuses=(JournalEntry.Status.POSTED, JournalEntry.Status.REVERSED)):
    """{account_id: (debit total, credit total)} for posted entries (reversed
    originals count too: their reversal cancels them) in the date range."""
    lines = JournalLine.objects.filter(entry__status__in=statuses)
    if date_from:
        lines = lines.filter(entry__date__gte=date_from)
    if date_to:
        lines = lines.filter(entry__date__lte=date_to)
    return {
        row["account_id"]: (row["d"] or ZERO, row["c"] or ZERO)
        for row in lines.values("account_id").annotate(d=Sum("debit"), c=Sum("credit"))
    }


def balance_of(account, date_to=None, date_from=None):
    d, c = account_balances(date_from, date_to).get(account.pk, (ZERO, ZERO))
    return account.signed(d, c)

