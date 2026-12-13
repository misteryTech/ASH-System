import datetime
from decimal import Decimal

from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.db.models import Count, F, Q, Sum
from django.shortcuts import render

from apps.accounts.models import User
from apps.inventory.cost_monitor import cost_monitor_counts, inventory_value
from apps.inventory.models import Brand, Category, InventoryActivityLog, Manufacturer, Product

ROLE_TEMPLATES = {
    User.Roles.ADMIN: "dashboard/admin_dashboard.html",
    User.Roles.OWNER: "dashboard/owner_dashboard.html",
    User.Roles.CEO: "dashboard/owner_dashboard.html",
    User.Roles.INVENTORY: "dashboard/inventory_dashboard.html",
    User.Roles.CASHIER: "dashboard/cashier_dashboard.html",
    User.Roles.ACCOUNTING: "dashboard/accounting_dashboard.html",
}


@login_required
def dashboard_view(request):
    role = request.user.role
    context = {}

    if request.user.is_superuser or role == User.Roles.ADMIN:
        context.update(
            {
                "total_users": User.objects.count(),
                "active_users": User.objects.filter(is_active=True).count(),
                "inactive_users": User.objects.filter(is_active=False).count(),
                "total_admins": User.objects.filter(role=User.Roles.ADMIN).count(),
                "total_owners": User.objects.filter(role=User.Roles.OWNER).count(),
                "total_ceos": User.objects.filter(role=User.Roles.CEO).count(),
                "total_inventory": User.objects.filter(role=User.Roles.INVENTORY).count(),
                "total_cashiers": User.objects.filter(role=User.Roles.CASHIER).count(),
                "total_accounting": User.objects.filter(role=User.Roles.ACCOUNTING).count(),
            }
        )
        template = "dashboard/admin_dashboard.html"
    else:
        template = ROLE_TEMPLATES.get(role, "dashboard/cashier_dashboard.html")

    business_viewer = role in (User.Roles.OWNER, User.Roles.CEO)

    if business_viewer or role == User.Roles.INVENTORY:
        context["cost_counts"] = cost_monitor_counts()

    if role == User.Roles.CASHIER:
        from apps.sales.models import Sale

        start = timezone.make_aware(datetime.datetime.combine(timezone.localdate(), datetime.time.min))
        context["my_sales_today"] = Sale.objects.filter(cashier=request.user, created_at__gte=start).aggregate(
            count=Count("id"), revenue=Sum("total"), items=Sum("item_count")
        )

    if business_viewer:
        context.update(_business_overview())

    if role == User.Roles.ACCOUNTING:
        context.update(_accounting_overview())

    if business_viewer:
        context["recent_inventory_activity"] = (
            InventoryActivityLog.objects.select_related("user", "product").all()[:10]
        )
        context["inventory_value"] = inventory_value()

    if role == User.Roles.INVENTORY:
        active_products = Product.objects.filter(is_active=True)
        context.update(
            {
                "total_products": active_products.count(),
                "total_categories": Category.objects.filter(is_active=True).count(),
                "total_brands": Brand.objects.filter(is_active=True).count(),
                "total_manufacturers": Manufacturer.objects.filter(is_active=True).count(),
                "total_stock_on_hand": active_products.aggregate(total=Sum("quantity_on_hand"))["total"] or 0,
                "low_stock_count": active_products.filter(quantity_on_hand__lte=F("reorder_level")).count(),
                "recent_products": Product.objects.filter(is_active=True)
                .select_related("category", "brand", "manufacturer")
                .order_by("-created_at")[:8],
                "products_by_category": Category.objects.filter(is_active=True)
                .annotate(product_count=Count("products", filter=Q(products__is_active=True)))
                .order_by("-product_count", "name")[:10],
                "products_by_brand": Brand.objects.filter(is_active=True)
                .annotate(product_count=Count("products", filter=Q(products__is_active=True)))
                .order_by("-product_count", "name")[:10],
                "products_by_manufacturer": Manufacturer.objects.filter(is_active=True)
                .annotate(product_count=Count("products", filter=Q(products__is_active=True)))
                .order_by("-product_count", "name")[:10],
            }
        )

    return render(request, template, context)


def _business_overview():
    """Owner/CEO: month-to-date figures from the books and a 30-day sales trend."""
    from apps.accounting.models import AccountingError
    from apps.accounting.reports import month_to_date, sales_trend

    try:
        mtd = month_to_date()
    except AccountingError:
        mtd = None
    trend = sales_trend(30)
    return {
        "mtd": mtd,
        "trend_labels": [day.strftime("%b %d") for day, _ in trend],
        "trend_values": [float(total) for _, total in trend],
    }


def _accounting_overview():
    """Accounting In-Charge: today's sales by payment method, cash expected vs
    counted, receivables, payables due soon and month-to-date net income."""
    from apps.accounting.models import AccountingError, CashClosing, SupplierBill
    from apps.accounting.reports import month_to_date, payment_method_totals, receivable_items
    from apps.accounting.services import drawer_summary
    from apps.sales.models import Customer, Sale

    today = timezone.localdate()
    start = timezone.make_aware(datetime.datetime.combine(today, datetime.time.min))
    cashier_ids = set(Sale.objects.filter(created_at__gte=start).values_list("cashier_id", flat=True)) - {None}
    closings = {c.cashier_id: c for c in CashClosing.objects.filter(date=today)}
    drawers = []
    for cashier in User.objects.filter(pk__in=cashier_ids | set(closings)).order_by("first_name", "username"):
        closing = closings.get(cashier.pk)
        expected = closing.expected_cash if closing else drawer_summary(cashier, today)["expected_cash"]
        drawers.append({"cashier": cashier, "expected": expected, "closing": closing})
    receivables = receivable_items(today)
    over_30 = sum(
        (item["amount"] for r in receivables for item in r["items"] if (today - item["date"]).days > 30),
        Decimal("0.00"),
    )
    soon = today + datetime.timedelta(days=7)
    bills_due = [b for b in SupplierBill.objects.select_related("supplier").exclude(status=SupplierBill.Status.PAID).filter(due_date__lte=soon)]
    try:
        mtd = month_to_date(today)
    except AccountingError:
        mtd = None
    methods = payment_method_totals(today)
    return {
        "today_methods": methods,
        "today_sales_total": sum((m["total"] for m in methods), Decimal("0.00")),
        "drawers": drawers,
        "cash_expected_total": sum((d["expected"] for d in drawers), Decimal("0.00")),
        "cash_counted_total": sum((d["closing"].counted_cash for d in drawers if d["closing"]), Decimal("0.00")),
        "receivables_total": Customer.objects.aggregate(t=Sum("credit_balance"))["t"] or Decimal("0.00"),
        "receivables_over_30": over_30,
        "bills_due": bills_due,
        "bills_due_total": sum((b.balance for b in bills_due), Decimal("0.00")),
        "mtd": mtd,
        "today": today,
    }
