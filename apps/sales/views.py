import datetime
import json
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.utils.http import url_has_allowed_host_and_scheme

from apps.accounts.models import User
from apps.accounts.permissions import (
    Permission, any_permission_required, has_full_access, permission_required, user_can,
)
from apps.inventory.models import Category, Product
from apps.inventory.reporting import format_period_label, get_quick_range
from apps.inventory.utils import barcode_value_for
from apps.notifications import services as notify
from apps.store import shortcuts
from apps.store.models import StoreSettings

from . import counter_orders, credit_requests, customer_log
from .forms import CreditPaymentForm, CustomerForm
from .models import CounterOrder, CreditLimitRequest, Customer, Sale, SaleReturn
from .services import SaleError, create_sale, record_credit_payment, unit_price


POS_PAYMENT_BUTTONS = {
    Sale.PaymentMethod.CASH: ("Cash", "bi-cash-stack"),
    Sale.PaymentMethod.E_WALLET: ("GCash / Maya", "bi-phone"),
    Sale.PaymentMethod.CARD: ("Card", "bi-credit-card"),
    Sale.PaymentMethod.CREDIT: ("Credit", "bi-journal-text"),
}


def _product_card(product):
    images = list(product.images.all())  # prefetched
    image = next((img for img in images if img.is_primary), images[0] if images else None)
    price = unit_price(product)
    return {
        "id": product.pk,
        "name": product.name,
        "sku": product.sku,
        "code": barcode_value_for(product),
        "brand": product.brand.name if product.brand_id else "",
        "category": product.category_id,
        "price": str(price),
        "regular": str(product.selling_price) if price < product.selling_price else "",
        "stock": product.quantity_on_hand,
        "low": 0 < product.quantity_on_hand <= product.reorder_level,
        "image": image.image.url if image else "",
        "unit": product.get_unit_of_measurement_display(),
    }


@permission_required(Permission.POS_SELL)
def pos_view(request):
    products = (
        Product.objects.filter(is_active=True, selling_price__gt=0)
        .select_related("brand", "category")
        .prefetch_related("images")
        .order_by("name")
    )
    cards = [_product_card(p) for p in products]
    category_ids = {card["category"] for card in cards}
    customers = [
        {
            "id": c.pk, "name": c.name, "phone": c.phone, "vip": c.is_vip, "discount": str(c.vip_discount),
            # Store credit: only customers who may buy on credit get these.
            "credit": c.can_buy_on_credit,
            "creditLimit": str(c.credit_limit),
            "creditBalance": str(c.credit_balance),
            "creditAvailable": str(c.credit_available),
        }
        for c in Customer.objects.filter(is_active=True).order_by("name")
    ]
    full_access = has_full_access(request.user)
    store = StoreSettings.load()
    return render(
        request,
        "sales/pos.html",
        {
            "products_data": cards,
            "customers_data": customers,
            "pos_settings": {
                "canDiscount": user_can(request.user, Permission.POS_DISCOUNT, request),
                "discountCap": None if full_access else str(store.max_manual_discount_percent),
                "preselectCustomer": request.GET.get("customer", ""),
                "order": _order_for_pos(request),
                "shortcuts": {a: k for a, k in shortcuts.resolve(store.pos_shortcuts).items() if k},
            },
            "can_register_customer": user_can(request.user, Permission.CUSTOMERS_MANAGE, request),
            "categories": Category.objects.filter(pk__in=category_ids).order_by("name"),
            # Short labels + icons so the payment buttons fit the cart panel.
            "payment_methods": [
                (value, label, POS_PAYMENT_BUTTONS.get(value, (label, "bi-wallet2")))
                for value, label in Sale.PaymentMethod.choices
            ],
            "shortcut_groups": shortcuts.as_groups([
                row
                for row in shortcuts.as_rows(store.pos_shortcuts)
                if row["key"] and (row["action"] != "discount" or user_can(request.user, Permission.POS_DISCOUNT, request))
            ]),
        },
    )


def _label_prices(cart):
    """{product id: printed label price} for lines the cashier kept after the
    POS warned that the scanned label's price was out of date. Bad values are
    ignored — this only feeds the Owner's notification, never the price."""
    found = {}
    for item in cart:
        raw = item.get("labelPrice")
        if raw in (None, ""):
            continue
        try:
            price = Decimal(str(raw)).quantize(Decimal("0.01"))
            found[int(item["id"])] = price
        except (InvalidOperation, TypeError, ValueError):
            continue
    return found


@permission_required(Permission.POS_SELL)
def checkout_view(request):
    if request.method != "POST":
        return redirect("sales:pos")
    try:
        cart = json.loads(request.POST.get("cart") or "[]")
        lines = [(item["id"], item["qty"]) for item in cart]
        label_prices = _label_prices(cart)
    except (ValueError, TypeError, KeyError, AttributeError):
        messages.error(request, "The cart could not be read. Please refresh the page and try again.")
        return redirect("sales:pos")

    tendered_raw = (request.POST.get("amount_tendered") or "").replace(",", "").strip()
    try:
        amount_tendered = Decimal(tendered_raw) if tendered_raw else None
    except InvalidOperation:
        amount_tendered = None
    if amount_tendered is not None and (not amount_tendered.is_finite() or amount_tendered < 0):
        amount_tendered = None

    manual_discount = None
    if request.POST.get("discount_type") in ("PERCENT", "AMOUNT"):
        manual_discount = {
            "type": request.POST["discount_type"],
            "value": request.POST.get("discount_value", ""),
            "reason": request.POST.get("discount_reason", ""),
        }

    order_id = request.POST.get("order_id", "")
    try:
        with transaction.atomic():
            # A counter order is locked so two cashiers cannot charge it twice.
            order = counter_orders.pending_order(int(order_id)) if order_id.isdigit() else None
            sale = create_sale(
                cashier=request.user,
                lines=lines,
                payment_method=request.POST.get("payment_method", ""),
                amount_tendered=amount_tendered,
                payment_reference=request.POST.get("payment_reference", ""),
                customer_id=request.POST.get("customer_id") or None,
                manual_discount=manual_discount,
                label_prices=label_prices,
                request=request,
            )
            if order is not None:
                counter_orders.mark_paid(order, sale, request.user)
    except (SaleError, counter_orders.OrderError) as exc:
        messages.error(request, str(exc))
        return redirect("sales:pos")

    done = f" Counter order #{order.code} is paid." if order is not None else ""
    messages.success(request, f"Sale {sale.receipt_number} completed — ₱{sale.total:,.2f}.{done}")
    return redirect(f"{reverse('sales:receipt', args=[sale.pk])}?new=1")


def _can_see_all_sales(request):
    return user_can(request.user, Permission.SALES_VIEW, request)


@login_required
def receipt_view(request, pk):
    sale = get_object_or_404(Sale.objects.prefetch_related("items"), pk=pk)
    own = sale.cashier_id == request.user.pk and user_can(request.user, Permission.POS_SELL, request)
    if not (own or _can_see_all_sales(request)):
        raise PermissionDenied
    return render(request, "sales/receipt.html", {"sale": sale, "is_new": request.GET.get("new") == "1"})


SALES_QUICK_PERIODS = {"today", "yesterday", "this_week", "this_month", "last_month"}


def _day_start(day):
    return timezone.make_aware(datetime.datetime.combine(day, datetime.time.min))


@login_required
def sale_list_view(request):
    see_all = _can_see_all_sales(request)
    if not (see_all or user_can(request.user, Permission.POS_SELL, request)):
        raise PermissionDenied

    sales = Sale.objects.select_related("cashier").prefetch_related("items")
    if not see_all:
        sales = sales.filter(cashier=request.user)

    quick = request.GET.get("quick", "today").strip()
    date_from_raw = request.GET.get("date_from", "").strip()
    date_to_raw = request.GET.get("date_to", "").strip()
    cashier_id = request.GET.get("cashier", "").strip()
    customer_id = request.GET.get("customer", "").strip()
    query = request.GET.get("q", "").strip()

    if date_from_raw or date_to_raw:
        quick = ""
        date_from = parse_date(date_from_raw) if date_from_raw else None
        date_to = parse_date(date_to_raw) if date_to_raw else None
    elif quick in SALES_QUICK_PERIODS:
        date_from, date_to = get_quick_range(quick, today=timezone.localdate())
    else:
        quick, date_from, date_to = "all", None, None

    if date_from:
        sales = sales.filter(created_at__gte=_day_start(date_from))
    if date_to:
        sales = sales.filter(created_at__lt=_day_start(date_to + datetime.timedelta(days=1)))
    if see_all and cashier_id.isdigit():
        sales = sales.filter(cashier_id=int(cashier_id))
    if customer_id.isdigit():
        sales = sales.filter(customer_id=int(customer_id))
    if query:
        sales = sales.filter(
            Q(receipt_number__icontains=query)
            | Q(items__product_name__icontains=query)
            | Q(customer_name__icontains=query)
            | Q(payment_reference__icontains=query.replace(" ", ""))
        ).distinct()

    # Voided sales stay in the list (marked VOID) but not in the totals.
    stats = sales.filter(voided_at__isnull=True).aggregate(
        count=Count("id"), revenue=Sum("total"), items=Sum("item_count"), cost=Sum("cost_total"),
        discounts=Sum("discount_amount"),
    )
    stats["voided"] = sales.filter(voided_at__isnull=False).count()
    stats["revenue"] = stats["revenue"] or Decimal("0.00")
    stats["profit"] = stats["revenue"] - (stats["cost"] or Decimal("0.00"))

    page_obj = Paginator(sales.order_by("-created_at", "-id"), 25).get_page(request.GET.get("page"))
    return render(
        request,
        "sales/sale_list.html",
        {
            "page_obj": page_obj,
            "stats": stats,
            "see_all": see_all,
            "cashiers": User.objects.filter(sales__isnull=False).distinct().order_by("first_name", "username")
            if see_all
            else [],
            "selected_cashier": cashier_id,
            "selected_customer": customer_id if customer_id.isdigit() else "",
            "selected_quick": quick,
            "date_from": date_from_raw,
            "date_to": date_to_raw,
            "query": query,
            "period_label": format_period_label(date_from, date_to),
        },
    )


# ---------- Customers ----------


def _customer_form(request, customer=None):
    can_set_vip = user_can(request.user, Permission.CUSTOMERS_VIP, request)
    can_set_credit = user_can(request.user, Permission.CUSTOMERS_CREDIT, request)
    form = CustomerForm(
        request.POST or None, request.FILES or None, instance=customer,
        can_set_vip=can_set_vip, can_set_credit=can_set_credit,
    )
    old_vip = customer.is_vip if customer else False
    old_percent = customer.discount_percent if customer else Decimal("0")
    old_limit = customer.credit_limit if customer else Decimal("0")
    before = customer_log.snapshot(customer)
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        if is_new:
            form.instance.created_by = request.user
        saved = form.save()
        customer_log.record(saved, before, request.user)
        if can_set_credit and saved.credit_limit != old_limit and (not is_new or saved.credit_limit):
            notify.customer_credit_changed(saved, request.user, old_limit)
        if is_new:
            notify.customer_registered(saved, request.user)
        elif can_set_vip and (saved.is_vip != old_vip or (saved.is_vip and saved.discount_percent != old_percent)):
            notify.customer_vip_changed(saved, request.user, old_vip, old_percent)
        messages.success(request, f"Customer '{saved.name}' {'registered' if is_new else 'updated'}.")
        if is_new and request.GET.get("next") == "pos" and user_can(request.user, Permission.POS_SELL, request):
            return redirect(f"{reverse('sales:pos')}?customer={saved.pk}")
        return redirect("sales:customer_edit", pk=saved.pk)
    if request.method == "POST":
        messages.error(request, "Please correct the errors below.")
    return form


@permission_required(Permission.CUSTOMERS_MANAGE)
def customer_list_view(request):
    customers = Customer.objects.select_related("created_by").annotate(
        purchases=Count("sales", filter=Q(sales__voided_at__isnull=True)),
        total_spent=Sum("sales__total", filter=Q(sales__voided_at__isnull=True))
    )
    query = request.GET.get("q", "").strip()
    vip = request.GET.get("vip", "")
    status = request.GET.get("status", "active")
    if query:
        customers = customers.filter(
            Q(name__icontains=query) | Q(phone__icontains=query) | Q(email__icontains=query)
            | Q(id_number__icontains=query)
        )
    if vip == "1":
        customers = customers.filter(is_vip=True)
    if status == "active":
        customers = customers.filter(is_active=True)
    elif status == "inactive":
        customers = customers.filter(is_active=False)
    page_obj = Paginator(customers.order_by("name"), 25).get_page(request.GET.get("page"))
    return render(
        request,
        "sales/customer_list.html",
        {
            "page_obj": page_obj,
            "query": query,
            "vip": vip,
            "status": status,
            "vip_count": Customer.objects.filter(is_vip=True, is_active=True).count(),
            "total_count": Customer.objects.filter(is_active=True).count(),
        },
    )


@permission_required(Permission.CUSTOMERS_MANAGE)
def customer_create_view(request):
    result = _customer_form(request)
    if not isinstance(result, CustomerForm):
        return result
    return render(request, "sales/customer_form.html", {"form": result, "customer": None})


@login_required
def customer_edit_view(request, pk):
    if not user_can(request.user, Permission.CUSTOMERS_MANAGE, request):
        # Owners, Accounting, ... follow customer links (e.g. older notifications)
        # to the read-only customer log instead.
        if any(user_can(request.user, p, request) for p in LOG_PERMISSIONS):
            return redirect("sales:customer_log", pk=pk)
        messages.error(request, "You do not have permission to access this page.")
        raise PermissionDenied
    customer = get_object_or_404(Customer, pk=pk)
    result = _customer_form(request, customer)
    if not isinstance(result, CustomerForm):
        return result
    sales = customer.sales.all()
    credit_sales = list(
        customer.sales.filter(payment_method=Sale.PaymentMethod.CREDIT).order_by("-created_at")[:30]
    )
    payments = list(customer.credit_payments.order_by("-created_at")[:30])
    ledger = sorted(
        [{"kind": "sale", "at": s.created_at, "obj": s} for s in credit_sales]
        + [{"kind": "payment", "at": p.created_at, "obj": p} for p in payments],
        key=lambda row: row["at"],
        reverse=True,
    )[:30]
    return render(
        request,
        "sales/customer_form.html",
        {
            "form": result,
            "customer": customer,
            "credit_ledger": ledger,
            "can_take_payment": user_can(request.user, Permission.CREDIT_PAYMENTS, request),
            "payment_form": CreditPaymentForm(),
            "recent_sales": sales.order_by("-created_at")[:10],
            "history": sales.aggregate(count=Count("id"), spent=Sum("total"), saved=Sum("discount_amount")),
            "can_see_receipts": _can_see_all_sales(request),
            "can_request_credit": user_can(request.user, Permission.CREDIT_REQUEST, request),
            "pending_credit_request": credit_requests.pending_for(customer),
            "last_credit_request": customer.credit_requests.exclude(status=CreditLimitRequest.Status.PENDING).first(),
        },
    )


@permission_required(Permission.CREDIT_PAYMENTS)
def credit_payment_view(request, pk):
    """Record money a customer paid toward their store-credit balance."""
    customer = get_object_or_404(Customer, pk=pk)
    back = reverse("sales:customer_edit", args=[pk]) if user_can(
        request.user, Permission.CUSTOMERS_MANAGE, request
    ) else reverse("sales:credit_list")
    if request.method != "POST":
        return redirect(back)
    form = CreditPaymentForm(request.POST)
    if not form.is_valid():
        for errors in form.errors.values():
            for error in errors:
                messages.error(request, error)
        return redirect(back)
    data = form.cleaned_data
    try:
        payment = record_credit_payment(
            customer=customer, amount=data["amount"], method=data["method"],
            reference=data["reference"], notes=data["notes"], user=request.user,
        )
    except SaleError as exc:
        messages.error(request, str(exc))
        return redirect(back)
    messages.success(
        request,
        f"Received ₱{payment.amount:,.2f} from {customer.name}. "
        + (f"Balance now ₱{payment.balance_after:,.2f}." if payment.balance_after else "Fully paid — no balance left."),
    )
    return redirect(back)


@permission_required(Permission.CREDIT_PAYMENTS)
def credit_list_view(request):
    """Customers with store credit: who owes what, and room left."""
    customers = Customer.objects.filter(Q(credit_limit__gt=0) | Q(credit_balance__gt=0))
    query = request.GET.get("q", "").strip()
    if query:
        customers = customers.filter(Q(name__icontains=query) | Q(phone__icontains=query) | Q(id_number__icontains=query))
    owing_only = request.GET.get("owing") == "1"
    if owing_only:
        customers = customers.filter(credit_balance__gt=0)
    totals = customers.aggregate(owed=Sum("credit_balance"), limit=Sum("credit_limit"))
    return render(
        request,
        "sales/credit_list.html",
        {
            "customers": customers.order_by("-credit_balance", "name"),
            "query": query,
            "owing_only": owing_only,
            "totals": totals,
            "payment_form": CreditPaymentForm(),
            "can_manage_customers": user_can(request.user, Permission.CUSTOMERS_MANAGE, request),
        },
    )


# ---------- Customer logs ----------

LOG_PERMISSIONS = (Permission.CUSTOMERS_MANAGE, Permission.CREDIT_PAYMENTS, Permission.FIN_REPORTS_VIEW)


def _log_filters(request, default_days):
    """(kind, date_from, date_to) from the query string. With no dates given,
    the last `default_days` days (None: all time)."""
    kind = request.GET.get("type", "")
    if kind not in customer_log.KIND_VALUES:
        kind = ""
    if "date_from" in request.GET or "date_to" in request.GET:
        date_from = parse_date(request.GET.get("date_from", "") or "")
        date_to = parse_date(request.GET.get("date_to", "") or "")
    elif default_days:
        date_to = timezone.localdate()
        date_from = date_to - datetime.timedelta(days=default_days - 1)
    else:
        date_from = date_to = None
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from
    return kind, date_from, date_to


def _period_text(date_from, date_to):
    if date_from and date_to:
        return f"{date_from:%b %d, %Y} – {date_to:%b %d, %Y}"
    if date_from:
        return f"From {date_from:%b %d, %Y}"
    if date_to:
        return f"Up to {date_to:%b %d, %Y}"
    return "All time"


def _render_logs(request, rows, context, title, with_customer):
    period = _period_text(context["date_from"], context["date_to"])
    fmt = request.GET.get("export")
    if fmt in ("csv", "xlsx"):
        from apps.accounting.exports import export_response

        return export_response(customer_log.export_report(rows, title, period, with_customer), fmt)
    params = request.GET.copy()
    params.pop("page", None)
    params.pop("export", None)
    context.update({
        "page_obj": Paginator(rows, 50).get_page(request.GET.get("page")),
        "querystring": params.urlencode(),
        "period": period,
        "kinds": customer_log.KINDS,
        "summary": {
            "events": len(rows),
            "charged": sum((r["amount"] for r in rows if r["kind"] == "credit_sale"), Decimal("0")),
            "paid": sum((r["amount"] for r in rows if r["kind"] == "payment"), Decimal("0")),
            "bought": sum((r["amount"] for r in rows if r["kind"] == "purchase"), Decimal("0")),
            "profile": sum(1 for r in rows if r["kind"] == "profile"),
        },
        "can_see_receipts": _can_see_all_sales(request),
        "can_manage_customers": user_can(request.user, Permission.CUSTOMERS_MANAGE, request),
        "can_take_payment": user_can(request.user, Permission.CREDIT_PAYMENTS, request),
    })
    return render(request, "sales/customer_logs.html", context)


def _unpaid_charges(customer):
    """The customer's charges not yet covered by payments (oldest paid
    first), with their age in days; None when they owe nothing."""
    if customer.credit_balance <= 0:
        return None
    from apps.accounting.reports import receivable_items

    today = timezone.localdate()
    for item in receivable_items(today):
        if item["customer"].pk == customer.pk:
            charges = [{**c, "days": (today - c["date"]).days} for c in item["items"]]
            return {"charges": charges, "oldest_days": max((c["days"] for c in charges), default=0)}
    return None


@any_permission_required(*LOG_PERMISSIONS)
def customer_logs_view(request):
    """What happened to every customer: profile changes, purchases and
    credit payments. Defaults to the last 30 days."""
    kind, date_from, date_to = _log_filters(request, default_days=30)
    query = request.GET.get("q", "").strip()
    rows = customer_log.events(kind=kind, date_from=date_from, date_to=date_to, query=query)
    context = {"customer": None, "kind": kind, "date_from": date_from, "date_to": date_to, "query": query}
    return _render_logs(request, rows, context, "Customer Logs", with_customer=True)


@any_permission_required(*LOG_PERMISSIONS)
def customer_log_view(request, pk):
    """The full history of one customer. Defaults to all time."""
    customer = get_object_or_404(Customer, pk=pk)
    kind, date_from, date_to = _log_filters(request, default_days=None)
    rows = customer_log.events(customer=customer, kind=kind, date_from=date_from, date_to=date_to)
    context = {"customer": customer, "kind": kind, "date_from": date_from, "date_to": date_to, "query": "",
               "unpaid": _unpaid_charges(customer)}
    return _render_logs(request, rows, context, f"Customer Log - {customer.name}", with_customer=False)


@permission_required(Permission.CREDIT_PAYMENTS)
def credit_history_view(request, pk):
    """The Store Credit page's history modal: a customer's credit payments
    and credit purchases (an HTML fragment loaded into the modal)."""
    customer = get_object_or_404(Customer, pk=pk)
    payments = customer.credit_payments.order_by("-created_at", "-pk")
    charges = customer.sales.filter(payment_method=Sale.PaymentMethod.CREDIT, voided_at__isnull=True).order_by("-created_at", "-pk")
    paid = payments.aggregate(total=Sum("amount"), count=Count("id"))
    charged = charges.aggregate(total=Sum("total"), count=Count("id"))
    # Returns refunded onto the account count against what was charged.
    credit_returns = SaleReturn.objects.filter(sale__customer=customer, refund_method=Sale.PaymentMethod.CREDIT).exclude(
        kind=SaleReturn.Kind.VOID
    ).order_by("-created_at")
    returned = credit_returns.aggregate(total=Sum("refund_amount"))["total"]
    if returned:
        charged["total"] = (charged["total"] or Decimal("0.00")) - returned
    return render(
        request,
        "sales/includes/credit_history.html",
        {
            "customer": customer,
            "payments": payments[:100],
            "charges": charges[:100],
            "paid": paid,
            "charged": charged,
            "last_payment": payments.first(),
            "credit_returns": credit_returns[:100],
            "can_see_receipts": _can_see_all_sales(request),
        },
    )


# ---------- Credit limit requests ----------


def _back(request, fallback):
    nxt = request.POST.get("next", "")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(nxt)
    return redirect(fallback)


@any_permission_required(Permission.CUSTOMERS_CREDIT, Permission.CREDIT_REQUEST)
def credit_requests_view(request):
    """Approvers (Set credit limits) see every request and decide; cashiers
    (Request credit limits) see their own requests."""
    can_decide = user_can(request.user, Permission.CUSTOMERS_CREDIT, request)
    requests = CreditLimitRequest.objects.select_related("customer")
    if not can_decide:
        requests = requests.filter(requested_by=request.user)
    status = request.GET.get("status", "PENDING" if can_decide else "")
    if status in CreditLimitRequest.Status.values:
        requests = requests.filter(status=status)
    else:
        status = ""
    query = request.GET.get("q", "").strip()
    if query:
        requests = requests.filter(Q(customer__name__icontains=query) | Q(customer__phone__icontains=query))
    page_obj = Paginator(requests, 25).get_page(request.GET.get("page"))
    pending = CreditLimitRequest.objects.filter(status=CreditLimitRequest.Status.PENDING)
    return render(request, "sales/credit_requests.html", {
        "page_obj": page_obj,
        "status": status,
        "query": query,
        "statuses": CreditLimitRequest.Status.choices,
        "can_decide": can_decide,
        "pending_count": pending.count() if can_decide else pending.filter(requested_by=request.user).count(),
    })


@any_permission_required(Permission.CREDIT_REQUEST, Permission.CUSTOMERS_CREDIT)
def credit_request_create_view(request, pk):
    customer = get_object_or_404(Customer, pk=pk)
    fallback = reverse("sales:customer_edit", args=[pk])
    if request.method != "POST":
        return redirect(fallback)
    try:
        credit_requests.request_limit(
            customer=customer, amount=request.POST.get("amount"), reason=request.POST.get("reason"), user=request.user,
        )
    except credit_requests.CreditRequestError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"Credit limit request for {customer.name} sent to the Owner / Accounting for approval.")
    return _back(request, fallback)


@permission_required(Permission.CUSTOMERS_CREDIT)
def credit_request_decide_view(request, pk):
    credit_request = get_object_or_404(CreditLimitRequest, pk=pk)
    fallback = reverse("sales:credit_requests")
    if request.method != "POST":
        return redirect(fallback)
    action = request.POST.get("action")
    try:
        if action == "approve":
            done = credit_requests.approve(
                request=credit_request, user=request.user,
                amount=request.POST.get("amount"), note=request.POST.get("note", ""),
            )
            messages.success(request, f"Approved: {done.customer.name}'s credit limit is now ₱{done.approved_limit:,.2f}.")
        elif action == "reject":
            credit_requests.reject(request=credit_request, user=request.user, note=request.POST.get("note", ""))
            messages.success(request, f"Rejected the credit limit request for {credit_request.customer.name}.")
        else:
            messages.error(request, "Choose approve or reject.")
    except credit_requests.CreditRequestError as exc:
        messages.error(request, str(exc))
    return _back(request, fallback)


@permission_required(Permission.CREDIT_REQUEST)
def credit_request_cancel_view(request, pk):
    credit_request = get_object_or_404(CreditLimitRequest, pk=pk)
    if request.method == "POST":
        try:
            credit_requests.cancel(request=credit_request, user=request.user)
            messages.success(request, "Request cancelled.")
        except credit_requests.CreditRequestError as exc:
            messages.error(request, str(exc))
    return _back(request, reverse("sales:credit_requests"))


@permission_required(Permission.CUSTOMERS_CREDIT)
def credit_limit_set_view(request, pk):
    """An approver sets, changes or removes a credit limit directly."""
    customer = get_object_or_404(Customer, pk=pk)
    fallback = reverse("accounting:report_customer_credit")
    if request.method != "POST":
        return redirect(fallback)
    try:
        saved = credit_requests.set_limit(
            customer=customer, amount=request.POST.get("amount"), user=request.user, note=request.POST.get("note", ""),
        )
    except credit_requests.CreditRequestError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{saved.name}'s credit limit is now ₱{saved.credit_limit:,.2f}.")
    return _back(request, fallback)


# ---------- Counter orders (from the public Shop page) ----------


@permission_required(Permission.POS_SELL)
def counter_orders_view(request):
    """Orders customers sent from the Shop page, waiting to be paid at the
    counter. The cashier checks the order with the customer, loads it into
    the POS and takes payment there."""
    counter_orders.expire_old_orders()
    today = timezone.localdate()
    scanned = counter_orders.order_id_from_scan(request.GET.get("q", ""))
    if scanned is not None:
        return redirect(f"{reverse('sales:pos')}?order={scanned}")
    query = request.GET.get("q", "").strip().lstrip("#")
    waiting = CounterOrder.objects.filter(status=CounterOrder.Status.PENDING).prefetch_related("items__product")
    if query:
        match = Q(customer_name__icontains=query) | Q(customer_phone__icontains=query)
        if query.isdigit():
            match |= Q(number=int(query))
        waiting = waiting.filter(match)
    waiting = list(waiting.order_by("created_at"))
    for order in waiting:
        order.problems = [
            f"{item.product_name}: only {item.product.quantity_on_hand} in stock"
            for item in order.items.all()
            if item.product.quantity_on_hand < item.quantity
        ] + [f"{item.product_name} is no longer sold" for item in order.items.all() if not item.product.is_active]
    done = CounterOrder.objects.filter(order_date=today).exclude(status=CounterOrder.Status.PENDING).select_related("sale")
    return render(request, "sales/counter_orders.html", {
        "live_state": [[o.pk, o.serving_by_name] for o in sorted(waiting, key=lambda o: o.pk)] if not query else None,
        "waiting": waiting,
        "done": done.order_by("-handled_at")[:30],
        "query": query,
        "can_see_receipts": _can_see_all_sales(request),
    })


@permission_required(Permission.POS_SELL)
def counter_orders_state_view(request):
    """Polled by the Counter Orders page: the waiting orders, so new ones and
    ones taken by another cashier show within seconds."""
    counter_orders.expire_old_orders()
    waiting = list(CounterOrder.objects.filter(status=CounterOrder.Status.PENDING).order_by("pk"))
    response = JsonResponse({
        "waiting": [[o.pk, o.serving_by_name] for o in waiting],
        # For the new-order alert shown to cashiers on every page.
        "orders": [
            {"id": o.pk, "code": o.code, "name": o.customer_name, "items": o.item_count,
             "total": f"{o.total:,.2f}", "serving": o.serving_by_name}
            for o in waiting
        ],
    })
    response["Cache-Control"] = "no-store"
    return response


@permission_required(Permission.POS_SELL)
def counter_order_call_view(request, pk):
    if request.method == "POST":
        try:
            order = counter_orders.call(pk, request.user)
            messages.success(request, f"Order #{order.code} called to the counter.")
        except counter_orders.OrderError as exc:
            messages.error(request, str(exc))
    return redirect("sales:counter_orders")


@any_permission_required(Permission.POS_SELL, Permission.SALES_VIEW)
def queue_dashboard_view(request):
    """Today's order queue: who is waiting, being served, done, and how long it takes."""
    return render(request, "sales/queue_dashboard.html", {
        "stats": counter_orders.queue_stats(),
        "can_sell": user_can(request.user, Permission.POS_SELL, request),
    })


@permission_required(Permission.POS_SELL)
def counter_order_cancel_view(request, pk):
    if request.method == "POST":
        try:
            order = counter_orders.cancel(pk, request.user, request.POST.get("reason", ""))
            messages.success(request, f"Order #{order.code} cancelled.")
        except counter_orders.OrderError as exc:
            messages.error(request, str(exc))
    return redirect("sales:counter_orders")


def _order_for_pos(request):
    """The counter order to load into the POS (?order=<id>), or None."""
    raw = request.GET.get("order", "")
    if not raw.isdigit():
        return None
    order = CounterOrder.objects.prefetch_related("items").filter(pk=int(raw)).first()
    if order is None or order.status != CounterOrder.Status.PENDING or order.order_date < timezone.localdate():
        messages.error(request, "That counter order is no longer waiting.")
        return None
    CounterOrder.objects.filter(pk=order.pk).update(
        serving_by_name=request.user.get_full_name() or request.user.username, serving_at=timezone.now()
    )
    who = " · ".join(x for x in (order.customer_name, order.customer_phone) if x)
    return {
        "id": order.pk,
        "code": order.code,
        "label": f"Order #{order.code}" + (f" — {who}" if who else ""),
        "note": order.note,
        "total": str(order.total),
        "items": [{"id": item.product_id, "qty": item.quantity} for item in order.items.all()],
    }
