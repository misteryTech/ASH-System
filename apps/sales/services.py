"""Checkout: the only code that creates sales.

create_sale() runs in one transaction: it locks the products, checks prices
and stock, takes the units out of the batches oldest-first via
stock_fifo.consume_stock_fifo (which also writes the activity log and
low-stock alerts), saves the sale and posts its journal entry
(accounting.services.post_sale). If anything fails, nothing changes.
"""

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounting import services as accounting
from apps.accounting.models import AccountingError
from apps.accounts.permissions import Permission, has_full_access, user_can
from apps.inventory.models import Product
from apps.inventory.stock_fifo import InsufficientStock, MovementType, consume_stock_fifo
from apps.notifications import services as notify
from apps.store.models import StoreSettings

from .models import CreditPayment, Customer, Sale, SaleItem

MAX_QUANTITY_PER_LINE = 9999
REFERENCE_PATTERN = re.compile(r"[A-Z0-9-]{4,64}")
CENT = Decimal("0.01")


class SaleError(Exception):
    """A checkout that can't go through; the message is shown to the cashier."""


def unit_price(product):
    """What the customer pays per unit: the discounted price when it is set
    and lower than the selling price, otherwise the selling price."""
    if product.discounted_price is not None and 0 < product.discounted_price < product.selling_price:
        return product.discounted_price
    return product.selling_price


def _merge_lines(lines):
    """[(product_id, qty), ...] -> {product_id: total qty}, validated."""
    merged = {}
    for product_id, quantity in lines:
        try:
            product_id, quantity = int(product_id), int(quantity)
        except (TypeError, ValueError):
            raise SaleError("The cart has an invalid item. Please refresh and try again.")
        if quantity <= 0:
            continue
        merged[product_id] = merged.get(product_id, 0) + quantity
    if not merged:
        raise SaleError("The cart is empty.")
    for quantity in merged.values():
        if quantity > MAX_QUANTITY_PER_LINE:
            raise SaleError(f"Quantity per item cannot exceed {MAX_QUANTITY_PER_LINE}.")
    return merged


def percent_of(amount, percent):
    """percent % of amount, rounded half-up to the centavo (pos.js does the same)."""
    return (amount * Decimal(percent) / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def _customer(customer_id):
    if customer_id in (None, ""):
        return None
    try:
        customer = Customer.objects.filter(pk=int(customer_id), is_active=True).first()
    except (TypeError, ValueError):
        customer = None
    if customer is None:
        raise SaleError("The selected customer was not found. Please pick the customer again.")
    return customer


def _discount(*, subtotal, customer, manual, cashier, request):
    """Return (type, percent or None, amount, reason). One discount per sale:
    a manual discount replaces the customer's VIP discount."""
    if manual:
        if cashier is None or not user_can(cashier, Permission.POS_DISCOUNT, request):
            raise SaleError("You are not allowed to give discounts.")
        kind, reason = manual.get("type"), (manual.get("reason") or "").strip()[:200]
        try:
            value = Decimal(str(manual.get("value"))).quantize(CENT)
        except (InvalidOperation, TypeError, ValueError):
            raise SaleError("Enter a valid discount.")
        if not value.is_finite() or value <= 0:
            raise SaleError("The discount must be more than zero.")
        if not reason:
            raise SaleError("Enter the reason for the discount.")
        if kind == "PERCENT":
            if value > 100:
                raise SaleError("A discount cannot be more than 100%.")
            percent, amount = value, percent_of(subtotal, value)
        elif kind == "AMOUNT":
            if value > subtotal:
                raise SaleError(f"The discount (₱{value:,.2f}) is more than the subtotal (₱{subtotal:,.2f}).")
            percent, amount = None, value
        else:
            raise SaleError("Choose percent or amount for the discount.")
        if not has_full_access(cashier):
            cap = StoreSettings.load().max_manual_discount_percent
            effective = value if kind == "PERCENT" else amount * 100 / subtotal
            if effective > cap:
                raise SaleError(
                    f"The most you can give is {cap.normalize():f}%. Ask an Administrator for a bigger discount."
                )
        return Sale.DiscountType.MANUAL, percent, amount, reason
    if customer is not None and customer.vip_discount > 0:
        percent = customer.discount_percent
        return Sale.DiscountType.VIP, percent, percent_of(subtotal, percent), ""
    return Sale.DiscountType.NONE, None, Decimal("0.00"), ""


def clean_payment_reference(payment_method, reference):
    """Required for e-wallet and card payments: the GCash/Maya reference no.
    or the card approval/transaction no. Spaces are removed and letters
    upper-cased so the same number always matches. None for cash and store credit."""
    if payment_method not in (Sale.PaymentMethod.E_WALLET, Sale.PaymentMethod.CARD):
        return None
    reference = re.sub(r"\s+", "", reference or "").upper()
    what = "GCash / Maya reference number" if payment_method == Sale.PaymentMethod.E_WALLET else "card transaction / approval number"
    if not reference:
        raise SaleError(f"Enter the {what} to confirm the payment.")
    if not REFERENCE_PATTERN.fullmatch(reference):
        raise SaleError(f"The {what} must be 4 to 64 letters, numbers or dashes.")
    return reference


def _check_credit_allowed(customer):
    if not customer.is_active:
        raise SaleError(f"{customer.name} is inactive and cannot buy on credit.")
    if not customer.has_id_on_file:
        raise SaleError(f"{customer.name} has no ID on file. Store credit needs the customer's ID card details.")
    if customer.credit_limit <= 0:
        raise SaleError(f"{customer.name} has no store credit. An authorised user can set a credit limit on the Customers page.")


def _reference_in_use(payment_method, reference):
    used = Sale.objects.filter(payment_method=payment_method, payment_reference=reference).first()
    label = Sale.PaymentMethod(payment_method).label
    where = f" on receipt {used.receipt_number}" if used else ""
    return SaleError(f"{label} transaction number {reference} was already used{where}. Check the number and try again.")


def create_sale(
    *, cashier, lines, payment_method, amount_tendered=None, payment_reference=None, customer_id=None,
    manual_discount=None, label_prices=None, request=None,
):
    """Complete a sale and return it. `lines` is [(product_id, quantity), ...];
    prices always come from the database, never from the browser.
    `payment_reference`: required for e-wallet and card payments.
    `manual_discount`: {"type": "PERCENT"|"AMOUNT", "value": ..., "reason": ...} or None.
    `label_prices`: {product_id: price printed on the scanned label} for items
    the cashier sold after the POS warned the label price was out of date;
    only used to tell the Owner / Administrators."""
    if payment_method not in Sale.PaymentMethod.values:
        raise SaleError("Choose a payment method.")
    payment_reference = clean_payment_reference(payment_method, payment_reference)
    if payment_reference and Sale.objects.filter(
        payment_method=payment_method, payment_reference=payment_reference
    ).exists():
        raise _reference_in_use(payment_method, payment_reference)
    wanted = _merge_lines(lines)
    customer = _customer(customer_id)
    on_credit = payment_method == Sale.PaymentMethod.CREDIT
    if on_credit and customer is None:
        raise SaleError("Pick the customer to charge this sale to (Store credit needs a registered customer).")

    with transaction.atomic():
        if on_credit:
            # Lock the customer so two checkouts can't both use the same credit.
            customer = Customer.objects.select_for_update().get(pk=customer.pk)
            _check_credit_allowed(customer)
        # Lock in id order so two checkouts can't deadlock on the same products.
        products = {
            p.pk: p for p in Product.objects.select_for_update().filter(pk__in=wanted).order_by("pk")
        }
        missing = set(wanted) - set(products)
        if missing:
            raise SaleError("Some items in the cart no longer exist. Please refresh and try again.")

        priced = []
        for product_id in sorted(wanted):
            product, quantity = products[product_id], wanted[product_id]
            if not product.is_active:
                raise SaleError(f"'{product.name}' is no longer for sale.")
            price = unit_price(product)
            if not price or price <= 0:
                raise SaleError(f"'{product.name}' has no selling price yet.")
            if quantity > product.quantity_on_hand:
                raise SaleError(
                    f"Not enough stock for '{product.name}': {product.quantity_on_hand} left, {quantity} in cart."
                )
            priced.append((product, quantity, price))

        subtotal = sum((price * quantity for _, quantity, price in priced), Decimal("0.00")).quantize(CENT)
        discount_type, discount_percent, discount_amount, discount_reason = _discount(
            subtotal=subtotal, customer=customer, manual=manual_discount, cashier=cashier, request=request
        )
        total = subtotal - discount_amount
        if discount_amount:
            floor = sum(
                ((p.minimum_selling_price or Decimal("0")) * quantity for p, quantity, _ in priced), Decimal("0.00")
            ).quantize(CENT)
            if total < floor:
                raise SaleError(
                    f"This discount brings the total (₱{total:,.2f}) below the minimum selling prices "
                    f"of these items (₱{floor:,.2f}). Give a smaller discount."
                )

        if on_credit and total > customer.credit_available:
            raise SaleError(
                f"{customer.name} has only ₱{customer.credit_available:,.2f} credit left "
                f"(limit ₱{customer.credit_limit:,.2f}, owes ₱{customer.credit_balance:,.2f}). "
                f"This sale is ₱{total:,.2f} — take part of it in cash or another payment."
            )

        if payment_method == Sale.PaymentMethod.CASH:
            if amount_tendered is None:
                raise SaleError("Enter the cash received.")
            amount_tendered = Decimal(amount_tendered).quantize(CENT)
            if amount_tendered < total:
                raise SaleError(f"Cash received (₱{amount_tendered:,.2f}) is less than the total (₱{total:,.2f}).")
        else:
            amount_tendered = total

        try:
            with transaction.atomic():  # savepoint: a duplicate reference raises below
                sale = Sale.objects.create(
                    cashier=cashier,
                    cashier_name=(cashier.get_full_name() or cashier.username) if cashier else "",
                    payment_method=payment_method,
                    payment_reference=payment_reference,
                    customer=customer,
                    customer_name=customer.name if customer else "",
                    item_count=sum(quantity for _, quantity, _ in priced),
                    subtotal=subtotal,
                    discount_type=discount_type,
                    discount_percent=discount_percent,
                    discount_amount=discount_amount,
                    discount_reason=discount_reason,
                    total=total,
                    amount_tendered=amount_tendered,
                    change_due=amount_tendered - total,
                )
        except IntegrityError:
            # Another checkout saved the same reference a moment ago.
            raise _reference_in_use(payment_method, payment_reference)
        sale.receipt_number = f"OR-{timezone.localdate():%Y%m%d}-{sale.pk:06d}"

        cost_total = Decimal("0.00")
        for product, quantity, price in priced:
            try:
                cost = consume_stock_fifo(
                    product, quantity, MovementType.SALE, reference=sale.receipt_number,
                    user=cashier, request=request,
                )
            except InsufficientStock as exc:
                raise SaleError(
                    f"Not enough stock for '{product.name}': {exc.available} left, {quantity} in cart."
                ) from exc
            SaleItem.objects.create(
                sale=sale, product=product, product_name=product.name, sku=product.sku,
                quantity=quantity, unit_price=price, line_total=(price * quantity).quantize(CENT),
                cost_total=cost,
            )
            cost_total += cost

        sale.cost_total = cost_total
        update = ["receipt_number", "cost_total"]
        if on_credit:
            customer.credit_balance += total
            customer.save(update_fields=["credit_balance", "updated_at"])
            sale.credit_balance_after = customer.credit_balance
            update.append("credit_balance_after")
        sale.save(update_fields=update)

        mismatches = []
        for product_id, label_price in (label_prices or {}).items():
            product = products.get(product_id)
            if product is not None and label_price != product.selling_price:
                mismatches.append((product, label_price, product.selling_price))
        try:
            accounting.post_sale(sale, user=cashier)
        except AccountingError as exc:
            raise SaleError(f"The sale was not saved: {exc}") from exc
        # Inside the transaction: a sale that rolls back sends nothing.
        notify.sale_completed(sale, label_mismatches=mismatches)
    return sale


def record_credit_payment(*, customer, amount, method, reference="", notes="", user=None):
    """The customer pays toward what they owe. Returns the CreditPayment.
    Paying more than the balance is refused (no negative balances)."""
    try:
        amount = Decimal(str(amount)).quantize(CENT)
    except (InvalidOperation, TypeError, ValueError):
        raise SaleError("Enter the amount paid.")
    if not amount.is_finite() or amount <= 0:
        raise SaleError("The amount paid must be more than ₱0.00.")
    if method not in CreditPayment.Method.values:
        raise SaleError("Choose how the customer paid.")
    reference = clean_payment_reference(method, reference) or ""

    with transaction.atomic():
        locked = Customer.objects.select_for_update().get(pk=customer.pk)
        if locked.credit_balance <= 0:
            raise SaleError(f"{locked.name} has no balance to pay.")
        if amount > locked.credit_balance:
            raise SaleError(
                f"{locked.name} owes only ₱{locked.credit_balance:,.2f}. Enter that amount or less."
            )
        locked.credit_balance -= amount
        locked.save(update_fields=["credit_balance", "updated_at"])
        payment = CreditPayment.objects.create(
            customer=locked,
            amount=amount,
            method=method,
            reference=reference,
            notes=(notes or "").strip()[:200],
            balance_after=locked.credit_balance,
            received_by=user,
            received_by_name=(user.get_full_name() or user.username) if user else "",
        )
        try:
            accounting.post_credit_payment(payment, user=user)
        except AccountingError as exc:
            raise SaleError(f"The payment was not saved: {exc}") from exc
        notify.credit_payment_received(payment)
    customer.credit_balance = locked.credit_balance
    return payment
