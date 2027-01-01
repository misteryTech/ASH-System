"""Product Catalog for the Owner: the active products as picture cards, with
prices and full details in a modal. Variations of one item share a card.
Read-only."""

from django.core.paginator import Paginator
from django.db.models import F, Prefetch, Q
from django.shortcuts import render

from apps.accounts.decorators import role_required
from apps.accounts.models import User

from .cost_monitor import margin_percent
from .models import Brand, Category, Product, ProductImage, sorted_images
from .services import shared_information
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


def old_physical_details(p):
    """(label, value) for details typed before they became specifications."""
    rows = [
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
    ]
    return [(label, value) for label, value in rows if value not in (None, "")]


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
        *old_physical_details(p),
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
    p.pictures = p.all_pictures
    p.details = _details(p)
    p.fits = [_fits(c) for c in p.compatibilities.all()]
    return p


def _card_keys(products):
    """What each card shows, by name: ("product", pk) or ("group", pk).
    Only ids and names are read, so paging counts cards, not variations."""
    cards = {}
    for pk, name, group_id, group_name in products.values_list(
        "pk", "name", "variation_group_id", "variation_group__name"
    ):
        key = ("group", group_id) if group_id else ("product", pk)
        cards.setdefault(key, ((group_name or name).casefold(), pk))
    return sorted(cards, key=cards.get)


def _cards(keys, matching):
    """The products to show for `keys`: a single product, or the first
    variation in `matching` carrying all active ones in .variations."""
    single_ids = [pk for kind, pk in keys if kind == "product"]
    group_ids = [pk for kind, pk in keys if kind == "group"]
    products = Product.objects.filter(is_active=True).filter(
        Q(pk__in=single_ids) | Q(variation_group__in=group_ids)
    ).select_related("category", "brand", "manufacturer", "location", "variation_group").prefetch_related(
        Prefetch("images", queryset=ProductImage.objects.order_by("-is_primary", "sort_order")),
        "variation_group__images", "attribute_values__attribute", "compatibilities",
    ).order_by("pk")
    matching_ids = set(matching.filter(variation_group__in=group_ids).values_list("pk", flat=True))

    members = {}
    for product in products:
        key = ("group", product.variation_group_id) if product.variation_group_id else ("product", product.pk)
        members.setdefault(key, []).append(_prepare(product))

    cards = []
    for key in keys:
        variations = members.get(key)
        if not variations:
            continue
        card = next((v for v in variations if v.pk in matching_ids), variations[0])
        card.card_name = card.name
        card.card_picture = card.pictures[0] if card.pictures else None
        if key[0] == "group":
            card.variations = variations
            card.card_name = card.variation_group.name
            # The window opens on the main product: its own images, or the
            # variations' photos while it has none.
            card.main_pictures = sorted_images(card.variation_group) or [v.pictures[0] for v in variations if v.pictures]
            card.card_picture = next(iter(card.main_pictures), None)
            information = dict(shared_information(variations))
            information = {label: value for label, value in information.items() if value != "—"}
            card.main_description = information.pop("Description", "")
            card.main_details = list(information.items())
            found = [v for v in variations if v.pk in matching_ids]
            for v in found:
                v.found = len(found) < len(variations)  # point out what a search or filter matched
            card.price_from = min(v.price_now for v in variations)
            card.price_to = max(v.price_now for v in variations)
            card.stock_total = sum(v.quantity_on_hand for v in variations)
            card.low_count = sum(v.quantity_on_hand <= v.reorder_level for v in variations)
        cards.append(card)
    return cards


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
    if category.isdecimal():
        products = products.filter(category_id=int(category))
    if brand.isdecimal():
        products = products.filter(brand_id=int(brand))
    if stock in STOCK_FILTERS:
        products = products.filter(STOCK_FILTERS[stock])

    page_obj = Paginator(_card_keys(products), PAGE_SIZE).get_page(request.GET.get("page"))
    page_obj.object_list = _cards(page_obj.object_list, products)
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
