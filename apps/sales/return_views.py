"""Returns & Exchanges pages: find a receipt, void it, take items back or
exchange them, and the printable return slip. The rules are in returns.py."""

import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.accounts.permissions import Permission, permission_required, user_can
from apps.inventory.models import Product
from apps.inventory.utils import barcode_value_for

from . import returns
from .models import Sale, SaleReturn
from .services import unit_price


def _can_see_all(request):
    return user_can(request.user, Permission.SALES_VIEW, request)


@login_required
def return_list_view(request):
    can_process = user_can(request.user, Permission.POS_RETURNS, request)
    see_all = _can_see_all(request)
    if not (can_process or see_all):
        raise PermissionDenied

    found_error = ""
    receipt = request.GET.get("receipt", "").strip().upper()
    if receipt and can_process:
        sale = Sale.objects.filter(receipt_number__iexact=receipt).first()
        if sale is not None:
            return redirect("sales:return_create", pk=sale.pk)
        found_error = f"No sale with receipt number {receipt}."

    records = SaleReturn.objects.select_related("sale").prefetch_related("items")
    if not see_all:
        records = records.filter(processed_by=request.user)
    query = request.GET.get("q", "").strip()
    if query:
        records = records.filter(
            Q(number__icontains=query) | Q(sale__receipt_number__icontains=query) | Q(sale__customer_name__icontains=query)
        )
    kind = request.GET.get("kind", "")
    if kind in SaleReturn.Kind.values:
        records = records.filter(kind=kind)
    page_obj = Paginator(records.order_by("-created_at", "-id"), 25).get_page(request.GET.get("page"))
    return render(
        request,
        "sales/returns/list.html",
        {
            "page_obj": page_obj, "can_process": can_process, "see_all": see_all, "receipt": receipt,
            "found_error": found_error, "query": query, "kind": kind, "kinds": SaleReturn.Kind.choices,
        },
    )


def _exchange_products():
    """Active, priced products in stock, for the exchange picker."""
    rows = []
    for p in Product.objects.filter(is_active=True, quantity_on_hand__gt=0).order_by("name"):
        price = unit_price(p)
        if price and price > 0:
            rows.append({
                "id": p.pk, "name": p.name, "sku": p.sku, "code": barcode_value_for(p),
                "price": f"{price:.2f}", "stock": p.quantity_on_hand,
            })
    return rows


def _int(value):
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


@permission_required(Permission.POS_RETURNS)
def return_create_view(request, pk):
    sale = get_object_or_404(Sale.objects.prefetch_related("items", "returns"), pk=pk)
    items = list(sale.items.all())

    if request.method == "POST":
        returned = [
            (item.pk, _int(request.POST.get(f"qty_{item.pk}")), request.POST.get(f"condition_{item.pk}") != "damaged")
            for item in items
        ]
        product_ids = request.POST.getlist("new_product")
        new_qtys = request.POST.getlist("new_qty")
        replacements = [(pid, _int(qty)) for pid, qty in zip(product_ids, new_qtys) if pid.isdecimal()]
        try:
            ret = returns.process_return(
                sale,
                returns=returned,
                replacements=replacements,
                reason=request.POST.get("reason", ""),
                refund_method=request.POST.get("refund_method") or None,
                collected_method=request.POST.get("collected_method") or None,
                payment_reference=request.POST.get("payment_reference", ""),
                amount_tendered=request.POST.get("amount_tendered") or None,
                user=request.user,
                request=request,
            )
        except returns.ReturnError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(request, f"{ret.get_kind_display()} {ret.number} saved.")
            return redirect(reverse("sales:return_detail", args=[ret.pk]) + "?new=1")

    lines = []
    for item in items:
        per_unit = returns.line_refund(item, 1) if item.quantity_returnable else 0
        lines.append({"item": item, "per_unit": per_unit, "all_back": returns.line_refund(item, item.quantity_returnable) if item.quantity_returnable else 0})
    return render(
        request,
        "sales/returns/create.html",
        {
            "sale": sale,
            "lines": lines,
            "history": sale.returns.prefetch_related("items").order_by("-created_at"),
            "void_blocked": returns.void_block_reason(sale),
            "refund_methods": returns.refund_methods(sale),
            "products_json": json.dumps(_exchange_products()),
            "post": request.POST if request.method == "POST" else None,
        },
    )


@permission_required(Permission.POS_RETURNS)
def sale_void_view(request, pk):
    sale = get_object_or_404(Sale, pk=pk)
    if request.method != "POST":
        return redirect("sales:return_create", pk=pk)
    try:
        ret = returns.void_sale(sale, user=request.user, reason=request.POST.get("reason", ""), request=request)
    except returns.ReturnError as exc:
        messages.error(request, str(exc))
        return redirect("sales:return_create", pk=pk)
    messages.success(request, f"Sale {sale.receipt_number} voided ({ret.number}).")
    return redirect(reverse("sales:return_detail", args=[ret.pk]) + "?new=1")


@login_required
def return_detail_view(request, pk):
    ret = get_object_or_404(SaleReturn.objects.select_related("sale").prefetch_related("items"), pk=pk)
    own = ret.processed_by_id == request.user.pk
    if not (own or user_can(request.user, Permission.POS_RETURNS, request) or _can_see_all(request)):
        raise PermissionDenied
    return render(request, "sales/returns/detail.html", {"ret": ret, "is_new": request.GET.get("new") == "1"})

