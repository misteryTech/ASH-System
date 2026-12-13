"""Voids, returns and exchanges — the only code that undoes a sale.

Each function runs in one transaction: the stock moves (stock_fifo), the
customer's credit balance, the record (SaleReturn) and the journal entry
(accounting) are saved together or not at all.

- Void: cancels a whole sale. Same day only, before the cashier's drawer for
  that day is closed, and only if nothing was returned from it yet. All
  stock goes back to the batches it came from and the sale's journal entry
  is reversed. The sale stays on record, marked voided.
- Return: some or all items come back. Each line is either put back in
  stock or marked damaged (Inventory Loss). The customer gets the share of
  what they paid (discounts included) back in cash or the original way.
- Exchange: a return plus other items given in their place at today's
  price. The customer pays the difference, or gets it back.
"""

from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounting import services as accounting
from apps.accounting.models import AccountingError, CashClosing
from apps.inventory.models import Product
from apps.inventory.stock_fifo import InsufficientStock, MovementType, consume_stock_fifo, return_sold_stock
from apps.notifications import services as notify

from .models import Customer, Sale, SaleItem, SaleReturn, SaleReturnItem
from .services import SaleError, clean_payment_reference, unit_price

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
Method = Sale.PaymentMethod


class ReturnError(SaleError):
    pass


def _name(user):
    return (user.get_full_name() or user.username) if user else ""


def _reason(reason):
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ReturnError("Give a reason (for example: wrong item, defective, customer changed mind).")
    return reason[:200]


def _reference(method, reference):
    try:
        return clean_payment_reference(method, reference) or ""
    except SaleError as exc:
        raise ReturnError(str(exc)) from exc


def _drawer_closed(cashier, date):
    return cashier is not None and CashClosing.objects.filter(cashier=cashier, date=date).exists()


# ---------------------------------------------------------------- void


def void_block_reason(sale, today=None):
    """Why this sale cannot be voided, or "" if it can."""
    today = today or timezone.localdate()
    if sale.is_voided:
        return "This sale is already voided."
    if timezone.localdate(sale.created_at) != today:
        return "A sale can only be voided on the day it was made. Use Return instead."
    if sale.returns.exists():
        return "Items were already returned from this sale. Use Return for the rest."
    if _drawer_closed(sale.cashier, today):
        return "The cashier's drawer for today is already closed. Use Return instead."
    return ""


def void_sale(sale, *, user, reason, request=None):
    reason = _reason(reason)
    with transaction.atomic():
        sale = Sale.objects.select_for_update().get(pk=sale.pk)
        blocked = void_block_reason(sale)
        if blocked:
            raise ReturnError(blocked)
        items = list(sale.items.select_for_update().select_related("product"))

        ret = SaleReturn.objects.create(
            sale=sale, kind=SaleReturn.Kind.VOID, reason=reason, processed_by=user, processed_by_name=_name(user),
            returned_total=sale.total, refund_amount=sale.total, refund_method=sale.payment_method,
            cost_restocked=sale.cost_total,
        )
        ret.number = f"VD-{timezone.localdate():%Y%m%d}-{ret.pk:06d}"
        ret.save(update_fields=["number"])

        for item in items:
            cost = return_sold_stock(
                item.product, item.quantity, sale.receipt_number, restock=True, user=user,
                remarks=f"Void {ret.number}: {reason}", request=request,
            )
            SaleReturnItem.objects.create(
                sale_return=ret, sale_item=item, product=item.product, product_name=item.product_name, sku=item.sku,
                quantity=item.quantity, unit_price=item.unit_price, line_total=item.line_total, cost_total=cost,
            )
            item.quantity_returned, item.amount_returned = item.quantity, item.line_total
            item.save(update_fields=["quantity_returned", "amount_returned"])

        if sale.payment_method == Method.CREDIT and sale.customer_id:
            customer = Customer.objects.select_for_update().get(pk=sale.customer_id)
            customer.credit_balance = max(customer.credit_balance - sale.total, ZERO)
            customer.save(update_fields=["credit_balance", "updated_at"])

        entry = accounting.existing_entry(accounting.Source.SALE, sale.pk)
        if entry is not None and entry.status == entry.Status.POSTED:
            try:
                accounting.reverse_entry(entry, user, reason=f"Void {ret.number}: {reason}")
            except AccountingError as exc:
                raise ReturnError(f"The sale was not voided: {exc}") from exc

        sale.voided_at, sale.voided_by, sale.void_reason = timezone.now(), user, reason
        sale.save(update_fields=["voided_at", "voided_by", "void_reason"])
        notify.sale_returned(ret)
    return ret


# ---------------------------------------------------------------- return / exchange


def line_refund(item, quantity):
    """What `quantity` units of a sale line are worth back: their share of
    what was actually paid (the sale's discount spread over its lines).
    Returning the last units of a line gives back exactly what is left, so
    the cents always add up to the line's paid amount."""
    sale = item.sale
    paid = item.line_total
    if sale.subtotal and sale.discount_amount:
        paid = (item.line_total * sale.total / sale.subtotal).quantize(CENT, rounding=ROUND_HALF_UP)
    if quantity >= item.quantity_returnable:
        return paid - item.amount_returned
    return (paid * quantity / item.quantity).quantize(CENT, rounding=ROUND_HALF_UP)


def refund_methods(sale):
    """How money can go back: cash always, or the way the customer paid."""
    methods = [Method.CASH]
    if sale.payment_method != Method.CASH:
        methods.append(sale.payment_method)
    return [(m, Method(m).label) for m in methods]


def process_return(
    sale, *, returns, replacements=(), reason, user, refund_method=None, collected_method=None,
    payment_reference=None, amount_tendered=None, request=None,
):
    """`returns`: [(sale_item_id, quantity, put_back_in_stock)].
    `replacements`: [(product_id, quantity)] given in exchange.
    Returns the SaleReturn. Raises ReturnError with nothing changed."""
    reason = _reason(reason)
    wanted = {}
    for item_id, qty, restock in returns:
        if qty and int(qty) > 0:
            wanted[int(item_id)] = (int(qty), bool(restock))
    if not wanted:
        raise ReturnError("Enter how many of which item the customer is returning.")
    new_lines = {}
    for product_id, qty in replacements:
        if qty and int(qty) > 0:
            new_lines[int(product_id)] = new_lines.get(int(product_id), 0) + int(qty)

    today = timezone.localdate()
    with transaction.atomic():
        sale = Sale.objects.select_for_update().get(pk=sale.pk)
        if sale.is_voided:
            raise ReturnError("This sale was voided; nothing is left to return.")
        items = {i.pk: i for i in sale.items.select_for_update().select_related("product", "sale")}
        returned_total = ZERO
        for item_id, (qty, _) in wanted.items():
            item = items.get(item_id)
            if item is None:
                raise ReturnError("That item is not on this receipt.")
            if qty > item.quantity_returnable:
                raise ReturnError(
                    f"Only {item.quantity_returnable} of '{item.product_name}' can still be returned "
                    f"({item.quantity_returned} of {item.quantity} already returned)."
                )
            returned_total += line_refund(item, qty)

        products = {p.pk: p for p in Product.objects.select_for_update().filter(pk__in=new_lines).order_by("pk")}
        priced = []
        for product_id in sorted(new_lines):
            product, qty = products.get(product_id), new_lines[product_id]
            if product is None or not product.is_active:
                raise ReturnError("An exchange item is no longer for sale. Refresh and try again.")
            price = unit_price(product)
            if not price or price <= 0:
                raise ReturnError(f"'{product.name}' has no selling price yet.")
            already = sum(q for i, (q, restock) in wanted.items() if restock and items[i].product_id == product_id)
            if qty > product.quantity_on_hand + already:
                raise ReturnError(f"Not enough stock for '{product.name}': {product.quantity_on_hand} left.")
            priced.append((product, qty, price))
        replacement_total = sum((price * qty for _, qty, price in priced), ZERO).quantize(CENT)

        difference = replacement_total - returned_total
        refund = collected = tendered = change = ZERO
        reference = ""
        if difference < 0:
            refund = -difference
            refund_method = refund_method or sale.payment_method
            if refund_method not in dict(refund_methods(sale)):
                raise ReturnError("Refund in cash or the way the customer paid.")
            if refund_method != Method.CASH and refund_method != Method.CREDIT:
                reference = _reference(refund_method, payment_reference)
        elif difference > 0:
            collected = difference
            if collected_method not in (Method.CASH, Method.E_WALLET, Method.CARD):
                raise ReturnError("Choose how the customer pays the difference (cash, e-wallet or card).")
            if collected_method == Method.CASH:
                tendered = Decimal(str(amount_tendered or 0)).quantize(CENT)
                if tendered < collected:
                    raise ReturnError(f"Cash received (₱{tendered:,.2f}) is less than the difference (₱{collected:,.2f}).")
                change = tendered - collected
            else:
                reference = _reference(collected_method, payment_reference)

        cash_moves = (refund and refund_method == Method.CASH) or (collected and collected_method == Method.CASH)
        if cash_moves and _drawer_closed(user, today):
            raise ReturnError("Your cash drawer for today is already closed, so no cash can go in or out.")

        if refund and refund_method == Method.CREDIT:
            customer = Customer.objects.select_for_update().get(pk=sale.customer_id)
            if refund > customer.credit_balance:
                raise ReturnError(
                    f"{customer.name} owes only ₱{customer.credit_balance:,.2f} on store credit. "
                    f"Refund the ₱{refund:,.2f} in cash instead."
                )
            customer.credit_balance -= refund
            customer.save(update_fields=["credit_balance", "updated_at"])

        ret = SaleReturn.objects.create(
            sale=sale, kind=SaleReturn.Kind.EXCHANGE if priced else SaleReturn.Kind.RETURN, reason=reason,
            processed_by=user, processed_by_name=_name(user),
            returned_total=returned_total, replacement_total=replacement_total,
            refund_amount=refund, refund_method=refund_method if refund else "",
            collected_amount=collected, collected_method=collected_method if collected else "",
            payment_reference=reference, amount_tendered=tendered, change_due=change,
        )
        ret.number = f"RT-{today:%Y%m%d}-{ret.pk:06d}"

        restocked = damaged = ZERO
        for item_id, (qty, restock) in wanted.items():
            item = items[item_id]
            value = line_refund(item, qty)
            cost = return_sold_stock(
                item.product, qty, sale.receipt_number, restock=restock, user=user,
                remarks=f"{ret.get_kind_display()} {ret.number}: {reason}", request=request,
            )
            if restock:
                restocked += cost
            else:
                damaged += cost
            SaleReturnItem.objects.create(
                sale_return=ret, sale_item=item, product=item.product, product_name=item.product_name, sku=item.sku,
                quantity=qty, unit_price=item.unit_price, line_total=value, cost_total=cost, restocked=restock,
            )
            item.quantity_returned += qty
            item.amount_returned += value
            item.save(update_fields=["quantity_returned", "amount_returned"])

        given = ZERO
        for product, qty, price in priced:
            try:
                cost = consume_stock_fifo(
                    product, qty, MovementType.SALE, reference=ret.number, user=user,
                    remarks=f"Exchange for {sale.receipt_number}", request=request,
                )
            except InsufficientStock as exc:
                raise ReturnError(f"Not enough stock for '{product.name}': {exc.available} left.") from exc
            SaleReturnItem.objects.create(
                sale_return=ret, product=product, product_name=product.name, sku=product.sku, quantity=qty,
                unit_price=price, line_total=(price * qty).quantize(CENT), cost_total=cost, is_replacement=True,
            )
            given += cost

        ret.cost_restocked, ret.cost_damaged, ret.cost_replacement = restocked, damaged, given
        ret.save(update_fields=["number", "cost_restocked", "cost_damaged", "cost_replacement"])
        try:
            accounting.post_sale_return(ret, user=user)
        except AccountingError as exc:
            raise ReturnError(f"The return was not saved: {exc}") from exc
        notify.sale_returned(ret)
    return ret
