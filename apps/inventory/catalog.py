"""Product Catalog for the Owner: the active products as picture cards, with
prices and full details in a modal. Read-only."""

from django.core.paginator import Paginator
from django.db.models import F, Prefetch, Q
from django.shortcuts import render

from apps.accounts.decorators import role_required
from apps.accounts.models import User

from .cost_monitor import margin_percent
from .models import Brand, Category, Product, ProductImage
from .utils import split_label_code

PAGE_SIZE = 24
STOCK_FILTERS = {
    "in": Q(quantity_on_hand__gt=0),
    "low": Q(quantity_on_hand__gt=0, quantity_on_hand__lte=F("reorder_level")),
    "out": Q(quantity_on_hand=0),
}


def _number(value, unit=""):
    """12.500 -> "12.5", without trailing zeros."""
    if value is None:
        return ""
    text = f"{value:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{text} {unit}".strip()


def _fits(compatibility):
    """One "fits this vehicle" line, e.g. "Toyota Vios 1.3 E (2013–2018)"."""
    c = compatibility
    text = " ".join(filter(None, [c.vehicle_brand, c.vehicle_model, c.vehicle_variant, c.vehicle_generation, c.engine_displacement]))
    text = text or c.get_vehicle_type_display()
    if c.year_from and c.year_to:
        years = str(c.year_from) if c.year_from == c.year_to else f"{c.year_from}–{c.year_to}"
    elif c.year_from:
        years = f"{c.year_from} onwards"
    else:
        years = f"up to {c.year_to}" if c.year_to else ""
    return f"{text} ({years})" if years else text


def _details(product):
    """(label, value) rows for the modal; empty ones are left out."""
    p = product
    rows = [
        ("SKU", p.sku),
        ("Barcode", p.barcode_number),
        ("Category", p.category.name),
        ("Brand", p.brand.name if p.brand else ""),
        ("Manufacturer", p.manufacturer.name if p.manufacturer else ""),
        ("Made by", p.made_by),
        ("Country of origin", p.country_of_origin),
        ("Model number", p.model_number),
        ("Part number", p.part_number),
        ("OEM number", p.oem_number),
        ("Alternate part number", p.alternate_part_number),
        ("Color", p.color),
        ("Material", p.material),
        ("Finish", p.finish),
        ("Size", p.size),
        ("Length", _number(p.length, "mm")),
        ("Width", _number(p.width, "mm")),
        ("Height", _number(p.height, "mm")),
        ("Diameter", _number(p.diameter, "mm")),
        ("Thickness", _number(p.thickness, "mm")),
        ("Weight", _number(p.weight)),
        ("Packaging", p.packaging_type),
        ("Quantity per package", p.quantity_per_package),
        ("Usual location", str(p.location) if p.location else ""),
    ]
    rows += [(v.attribute.name, f"{v.value} {v.attribute.unit}".strip()) for v in p.attribute_values.all()]
    return [(label, value) for label, value in rows if value not in (None, "")]


def _prepare(product):
    from apps.sales.services import unit_price  # sales imports inventory

    p = product
    p.price_now = unit_price(p)
    p.on_sale = p.price_now < p.selling_price
    p.margin = margin_percent(p.price_now, p.cost_price) if p.cost_price else None
    p.profit = p.price_now - p.cost_price
    p.pictures = list(p.images.all())
    p.details = _details(p)
    p.fits = [_fits(c) for c in p.compatibilities.all()]
    return p


@role_required(User.Roles.OWNER, User.Roles.ADMIN)
def catalog_view(request):
    query, _ = split_label_code(request.GET.get("q", ""))  # a scanned label works as a search
    category = request.GET.get("category", "")
    brand = request.GET.get("brand", "")
    stock = request.GET.get("stock", "")

    products = Product.objects.filter(is_active=True)
    if query:
        products = products.filter(
            Q(name__icontains=query) | Q(sku__icontains=query) | Q(barcode_number__icontains=query)
            | Q(part_number__icontains=query) | Q(oem_number__icontains=query) | Q(brand__name__icontains=query)
        )
    if category.isdigit():
        products = products.filter(category_id=int(category))
    if brand.isdigit():
        products = products.filter(brand_id=int(brand))
    if stock in STOCK_FILTERS:
        products = products.filter(STOCK_FILTERS[stock])
    products = products.select_related("category", "brand", "manufacturer", "location").prefetch_related(
        Prefetch("images", queryset=ProductImage.objects.order_by("-is_primary", "sort_order")),
        "attribute_values__attribute", "compatibilities",
    ).order_by("name", "pk")

    page_obj = Paginator(products, PAGE_SIZE).get_page(request.GET.get("page"))
    for product in page_obj:
        _prepare(product)
    params = request.GET.copy()
    params.pop("page", None)
    return render(request, "inventory/catalog.html", {
        "page_obj": page_obj,
        "query": query,
        "category_filter": category,
        "brand_filter": brand,
        "stock_filter": stock,
        "querystring": params.urlencode(),
        "filtered": bool(query or category or brand or stock),
        "categories": Category.objects.filter(is_active=True).order_by("name"),
        "brands": Brand.objects.filter(is_active=True).order_by("name"),
    })
