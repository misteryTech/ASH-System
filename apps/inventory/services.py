import re

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q

from .models import (
    StorageLocation,
    OPTIONAL_PRODUCT_IMAGES,
    Brand,
    Category,
    InventoryActivityLog,
    Manufacturer,
    Product,
    ProductAttribute,
    ProductAttributeValue,
    ProductPriceHistory,
    ProductVariationGroup,
    sorted_images,
)
from .utils import barcode_value_for
from .validators import normalize_name

PRICE_FIELDS = [
    "cost_price",
    "wholesale_price",
    "retail_price",
    "suggested_retail_price",
    "selling_price",
    "discounted_price",
    "minimum_selling_price",
]

# Fields tracked by the inventory activity log when a product is edited.
# Deliberately narrower than every Product field — spec section 6's list
# (name/SKU/barcode/category/brand/manufacturer/part & OEM number/color/
# size/price/reorder level/status) plus PRICE_FIELDS above.
TRACKED_PRODUCT_FIELDS = (
    ["name", "sku", "barcode_number", "category", "brand", "manufacturer",
     "part_number", "oem_number", "color", "size", "reorder_level", "location", "is_active"]
    + PRICE_FIELDS
)
_FK_DISPLAY_MODELS = {
    "category": Category, "brand": Brand, "manufacturer": Manufacturer, "location": StorageLocation,
}

# Fields written when an existing product is edited. Excludes the stock total
# (owned by stock_fifo.py) and the creation fields, which never change.
_EDITABLE_PRODUCT_FIELDS = [
    field.name
    for field in Product._meta.concrete_fields
    if not field.primary_key and field.name not in {"quantity_on_hand", "created_at", "created_by"}
]


def _code_from(text, length):
    letters = re.sub(r"[^A-Za-z0-9]", "", text or "").upper()
    if not letters:
        return "GEN"
    return letters[:length].ljust(length, "X")


def generate_sku(category, brand=None, attempts=20):
    """Build a unique SKU like BOLT-BOS-00001. Retries on collision since
    MySQL has no native sequence object to reserve a number atomically."""
    category_code = _code_from(category.name if category else "", 4)
    brand_code = _code_from(brand.name if brand else "GEN", 3)
    prefix = f"{category_code}-{brand_code}-"

    existing_max = 0
    for sku in Product.all_objects.filter(sku__startswith=prefix).values_list("sku", flat=True):
        match = re.match(rf"^{re.escape(prefix)}(\d+)$", sku)
        if match:
            existing_max = max(existing_max, int(match.group(1)))

    for i in range(1, attempts + 1):
        candidate = f"{prefix}{existing_max + i:05d}"
        if not Product.all_objects.filter(Q(sku=candidate) | Q(barcode_number=candidate)).exists():
            return candidate

    raise RuntimeError("Could not generate a unique SKU after multiple attempts.")


def _without_unit(value, unit):
    """"10 mm" -> "10" when the attribute already shows "mm" after its value."""
    if not unit:
        return value
    return re.sub(rf"(?<=\d)\s*{re.escape(unit)}$", "", value, flags=re.IGNORECASE)


@transaction.atomic
def save_specifications(product, rows):
    """Make `rows` ([(attribute name, value)]) the product's specifications.
    Attribute names not used before are added, so they are suggested next time."""
    current = {spec.attribute_id: spec for spec in product.attribute_values.all()}
    for name, value in rows:
        attribute, _ = ProductAttribute.objects.get_or_create(
            normalized_name=normalize_name(name), defaults={"name": " ".join(name.split())}
        )
        value = _without_unit(value, attribute.unit)
        spec = current.pop(attribute.pk, None)
        if spec is None:
            ProductAttributeValue.objects.create(product=product, attribute=attribute, value=value)
        elif spec.value != value:
            spec.value = value
            spec.save(update_fields=["value"])
    for removed in current.values():
        removed.delete()


def set_variation_photo(product, upload):
    """A variation has one photo: replace it, or add the first one."""
    photo = main_picture(product)
    if photo is None:
        product.images.create(image=upload, is_primary=True)
    else:
        photo.image = upload
        photo.is_primary = True
        photo.save(update_fields=["image", "is_primary"])


@transaction.atomic
def rename_main_product(group, name, user, request=None):
    """Rename the main product, and with it its variations."""
    if name != group.name:
        group.name = name
        group.save(update_fields=["name", "updated_at"])
    sync_variation_names(group, user, request=request)


@transaction.atomic
def update_main_product(group, name, changes, user, request=None):
    """Save the main product's name and `changes` ({field: value}) to all its
    variations. Raises ValidationError, saving nothing, if one can't have them."""
    if changes:
        for product in group.products.select_related("manufacturer", "variation_group").order_by("pk"):
            before = snapshot_product_fields(product)
            for field_name, value in changes.items():
                setattr(product, field_name, value)
            try:
                product.validate_constraints()
            except ValidationError as exc:
                raise ValidationError([f"{product.variation_name}: {message}" for message in exc.messages])
            product.updated_by = user
            product.save(update_fields=[*changes, "updated_by", "updated_at"])
            record_product_field_changes(product, before, user, request=request)
    rename_main_product(group, name, user, request=request)


def variation_key(variation):
    """Two variations of one product are the same when all of these are."""
    return (
        normalize_name(variation.variation_name), normalize_name(variation.country_of_origin), variation.manufacturer_id
    )


def variation_labels(variations):
    """A label for each: its name, plus the country, and if needed the
    manufacturer, where several have the same name: "Red (Japan)"."""
    by_name = {}
    for variation in variations:
        by_name.setdefault(normalize_name(variation.variation_name), []).append(variation)
    labels = []
    for variation in variations:
        same = by_name[normalize_name(variation.variation_name)]
        parts = []
        if len(same) > 1:
            parts.append(variation.country_of_origin)
            if len({normalize_name(v.country_of_origin) for v in same}) < len(same) and variation.manufacturer:
                parts.append(variation.manufacturer.name)
        # Not "Japan (Japan, NGK)" when the country itself is the name.
        parts = [p for p in parts if p and normalize_name(p) != normalize_name(variation.variation_name)]
        labels.append(f"{variation.variation_name} ({', '.join(parts)})" if parts else variation.variation_name)
    return labels


def sync_variation_names(group, user, request=None):
    """Make every product name "Main name - label", logging what changes."""
    variations = list(group.live_products.exclude(variation_name="").select_related("manufacturer").order_by("pk"))
    for product, label in zip(variations, variation_labels(variations)):
        name = Product.full_variation_name(group.name, label)[:200]
        if product.name == name:
            continue
        before = snapshot_product_fields(product)
        product.name = name
        product.normalized_name = normalize_name(name)
        product.updated_by = user
        product.save(update_fields=["name", "normalized_name", "updated_by", "updated_at"])
        record_product_field_changes(product, before, user, request=request)


def find_registered(name, category, brand, exclude_group=None):
    """The product already registered under this name, category and brand (for
    one with variations, its first variation), or None."""
    group = ProductVariationGroup.objects.filter(
        name__iexact=" ".join(name.split()), products__category=category, products__brand=brand,
        products__deleted_at=None,
    ).exclude(pk=exclude_group.pk if exclude_group else None).first()
    if group:
        return group.live_products.order_by("pk").first()
    return Product.objects.filter(
        normalized_name=normalize_name(name), category=category, brand=brand, variation_group=None, is_active=True
    ).first()


def find_same_name(name):
    """Any registered product with this name, whatever its category or brand
    (for one with variations, its first variation), or None."""
    return Product.objects.filter(
        Q(variation_group__name__iexact=" ".join(name.split()))
        | Q(variation_group=None, normalized_name=normalize_name(name), is_active=True)
    ).select_related("category", "brand", "variation_group").order_by("-variation_group", "pk").first()


def convert_to_variation(product, variation_name):
    """Turn a single product into the first variation of a new main product.
    Its stock, prices and history stay; its images become the main product's."""
    group = ProductVariationGroup.objects.create(name=product.name)
    for order, image in enumerate(sorted_images(product)):
        group.images.create(image=image.image.name, is_primary=order == 0, sort_order=order)
        image.delete()  # the record only; the file is now the main product's
    product.variation_group = group
    product.variation_name = variation_name
    product.save(update_fields=["variation_group", "variation_name", "updated_at"])
    return group


def shared_information(variations):
    """(label, value) rows describing the item itself; country, manufacturer
    and unit are listed with each variation. A detail that is not
    the same for every variation reads "Differs per variation"; specifications
    that differ go to variation.own_specs instead."""
    def shared(get):
        values = {str(get(v) or "") for v in variations}
        return values.pop() if len(values) == 1 else "Differs per variation"

    info = [
        ("Category", shared(lambda v: v.category)),
        ("Brand", shared(lambda v: v.brand)),
        ("Made by", shared(lambda v: v.made_by)),
    ]
    specs = [
        {s.attribute.name: f"{s.value} {s.attribute.unit}".strip() for s in v.attribute_values.all()} for v in variations
    ]
    common = {name: value for name, value in specs[0].items() if all(own.get(name) == value for own in specs)}
    for variation, own in zip(variations, specs):
        variation.own_specs = [(name, value) for name, value in own.items() if name not in common]
    info += common.items()
    info.append(("Description", shared(lambda v: v.description or v.short_description)))
    return [(label, value or "—") for label, value in info]


def product_rows(products, mark_matches=False):
    """One row per single product and one per variation group, in the order of
    `products`. A group lists all its variations, even if only some are in
    `products`; with mark_matches those get is_match=True."""
    products = list(products)
    members = {}
    group_ids = {p.variation_group_id for p in products if p.variation_group_id}
    for variation in Product.objects.filter(variation_group__in=group_ids).select_related(
        "category", "brand", "manufacturer", "location", "variation_group"
    ).prefetch_related("images", "attribute_values__attribute").order_by("pk"):
        members.setdefault(variation.variation_group_id, []).append(variation)

    found = {p.pk for p in products}
    rows, done = [], set()
    for product in products:
        group_id = product.variation_group_id
        if not group_id:
            rows.append({"product": product, "group": None})
            continue
        if group_id in done:
            continue
        done.add(group_id)
        variations = members[group_id]
        for variation in variations:
            variation.picture = main_picture(variation)
            variation.is_match = mark_matches and variation.pk in found
        prices = [v.selling_price for v in variations]
        rows.append({
            "product": product,
            "group": product.variation_group,
            "variations": variations,
            "information": shared_information(variations),
            "pictures": sorted_images(product.variation_group),
            # Shown when the main product has no image yet.
            "first_photo": next((v.picture for v in variations if v.picture), None),
            "stock": sum(v.quantity_on_hand for v in variations),
            "low_count": sum(v.is_active and v.quantity_on_hand <= v.reorder_level for v in variations),
            "inactive_count": sum(not v.is_active for v in variations),
            "all_inactive": not any(v.is_active for v in variations),
            "price_from": min(prices),
            "price_to": max(prices),
        })
    return rows


def reusable_variations(exclude_group=None):
    """Variation lists already registered, to copy onto another item:
    [{"id", "name", "rows": [{"variation", "country_of_origin", "manufacturer"}]}]
    by name. Country and manufacturer are given only where they differ within
    the group; otherwise they belong to that item, not to the variation."""
    products = Product.objects.filter(variation_group__isnull=False).exclude(variation_name="")
    if exclude_group is not None:
        products = products.exclude(variation_group=exclude_group)
    groups = {}
    for group_id, name, variation, country, manufacturer in products.order_by("variation_group__name", "variation_group_id", "pk").values_list(
        "variation_group_id", "variation_group__name", "variation_name", "country_of_origin",
        "manufacturer_id",
    ):
        group = groups.setdefault(group_id, {"id": group_id, "name": name, "rows": []})
        group["rows"].append({
            "variation": variation, "country_of_origin": country, "manufacturer": manufacturer or "",
        })
    for group in groups.values():
        for field in ("country_of_origin", "manufacturer"):
            if len({row[field] for row in group["rows"]}) == 1:
                for row in group["rows"]:
                    row[field] = ""
    return list(groups.values())


def main_picture(owner):
    """The main image of a Product or ProductVariationGroup itself, or None,
    from prefetched images (no extra query)."""
    return next(iter(sorted_images(owner)), None)


def find_possible_duplicates(name, category=None, brand=None, size="", exclude_pk=None):
    """Non-blocking 'possible duplicate' search on normalized composite
    identity (name + category + brand [+ size]). Exact identifiers (SKU,
    barcode, OEM/part number) are enforced separately via hard DB constraints
    and regular form validation — this is a softer, reviewable warning."""
    normalized = normalize_name(name)
    if not normalized:
        return Product.objects.none()

    queryset = Product.objects.filter(normalized_name=normalized, is_active=True)
    if category is not None:
        queryset = queryset.filter(category=category)
    if brand is not None:
        queryset = queryset.filter(brand=brand)
    if size:
        queryset = queryset.filter(size__iexact=size)
    if exclude_pk:
        queryset = queryset.exclude(pk=exclude_pk)
    return queryset


@transaction.atomic
def save_product_with_price_history(product, user, price_snapshot_before=None):
    """Save a product, logging any price-field changes to ProductPriceHistory.
    `price_snapshot_before` is a dict of {field_name: old_value} captured by
    the caller before mutating the in-memory instance (None for new products).
    """
    is_new = product.pk is None
    product.updated_by = user
    if is_new:
        product.created_by = user
    product.full_clean()
    if is_new:
        product.save()
    else:
        # Never write quantity_on_hand from an edit: the instance was loaded
        # before the form was submitted, and stock may have moved since.
        # stock_fifo.py is the only writer of that field.
        product.save(update_fields=_EDITABLE_PRODUCT_FIELDS)
        product.quantity_on_hand = (
            Product.objects.filter(pk=product.pk).values_list("quantity_on_hand", flat=True).get()
        )

    if is_new:
        for field_name in PRICE_FIELDS:
            new_value = getattr(product, field_name)
            if new_value:
                ProductPriceHistory.objects.create(
                    product=product, field_name=field_name, old_price=None, new_price=new_value, changed_by=user
                )
    elif price_snapshot_before:
        for field_name in PRICE_FIELDS:
            old_value = price_snapshot_before.get(field_name)
            new_value = getattr(product, field_name)
            if old_value != new_value:
                ProductPriceHistory.objects.create(
                    product=product,
                    field_name=field_name,
                    old_price=old_value,
                    new_price=new_value,
                    changed_by=user,
                )

    return product


def _get_client_ip(request):
    if request is None:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def record_activity(
    *,
    user,
    action,
    product=None,
    quantity_before=None,
    quantity_changed=None,
    quantity_after=None,
    reference_type="",
    reference_id="",
    field_name="",
    previous_value="",
    new_value="",
    remarks="",
    activity_date=None,
    request=None,
):
    """Create one immutable InventoryActivityLog row. Called from inside the
    same transaction.atomic() block as the operation it records, so a failed
    operation rolls back its log entry too (no false-positive audit rows).
    `activity_date` is the business date the action pertains to (e.g. the
    date stock was actually received) — leave it None for actions with no
    such date; the log list falls back to created_at's date for those."""
    return InventoryActivityLog.objects.create(
        user=user,
        action=action,
        product=product,
        product_name_snapshot=product.name if product else "",
        sku_snapshot=product.sku if product else "",
        barcode_snapshot=barcode_value_for(product) if product else "",
        quantity_before=quantity_before,
        quantity_changed=quantity_changed,
        quantity_after=quantity_after,
        reference_type=reference_type,
        reference_id=reference_id,
        field_name=field_name,
        previous_value=previous_value or "",
        new_value=new_value or "",
        remarks=remarks,
        activity_date=activity_date,
        ip_address=_get_client_ip(request),
    )


def get_image_slots(product):
    """Map the images of a product (or variation group) onto the fixed form slots.

    "main" is the primary image; "optional_1".."optional_N" are the remaining
    images in display order. Returns {slot_name: image or None}.
    """
    slots = {"main": None}
    slots.update({f"optional_{i}": None for i in range(1, OPTIONAL_PRODUCT_IMAGES + 1)})
    if product is None or product.pk is None:
        return slots

    images = list(product.images.all())
    main = next((img for img in images if img.is_primary), images[0] if images else None)
    slots["main"] = main
    others = [img for img in images if img is not main]
    for i, img in enumerate(others[:OPTIONAL_PRODUCT_IMAGES], start=1):
        slots[f"optional_{i}"] = img
    return slots


def save_product_images(product, images_form):
    """Apply a valid ProductImagesForm to `product` (or a variation group): replace, add or remove the
    image in each slot, then make sure the product still has a primary image."""
    current = get_image_slots(product)
    data = images_form.cleaned_data

    with transaction.atomic():
        for sort_order, slot in enumerate(images_form.SLOT_NAMES):
            upload = data.get(f"{slot}_image")
            existing = current.get(slot)
            if upload:
                if existing:
                    existing.image = upload
                    existing.save(update_fields=["image"])
                else:
                    product.images.create(image=upload, is_primary=(slot == "main"), sort_order=sort_order)
            elif data.get(f"{slot}_remove") and existing:
                existing.delete()

        main = product.images.filter(is_primary=True).first()
        if main is None:
            # Main image was removed (or never set): promote the first remaining image.
            main = product.images.first()
            if main:
                main.is_primary = True
                main.save(update_fields=["is_primary"])
        if main:
            product.images.exclude(pk=main.pk).filter(is_primary=True).update(is_primary=False)


# Stock quantities are changed only by stock_fifo.py (receive_stock /
# consume_stock_fifo / consume_from_batch), which replaced add_stock().


def snapshot_product_fields(product):
    """Capture the tracked fields of a product before it's mutated, for
    diffing in record_product_field_changes(). FK fields are captured by id
    (via the _id attribute) so they compare cleanly against the post-save
    instance without triggering extra queries."""
    snapshot = {}
    for field_name in TRACKED_PRODUCT_FIELDS:
        if field_name in _FK_DISPLAY_MODELS:
            snapshot[field_name] = getattr(product, f"{field_name}_id")
        else:
            snapshot[field_name] = getattr(product, field_name)
    return snapshot


def _display_value(field_name, value):
    if field_name in _FK_DISPLAY_MODELS:
        if value is None:
            return ""
        obj = _FK_DISPLAY_MODELS[field_name].objects.filter(pk=value).first()
        return str(obj) if obj else f"#{value}"
    if value is None or value == "":
        return ""
    return str(value)


def record_product_field_changes(product, before, user, request=None):
    """Diff `before` (from snapshot_product_fields, captured pre-save)
    against the now-saved `product` and write one InventoryActivityLog row
    per field that actually changed. Fields with no change are skipped
    entirely — no duplicate/no-op log rows."""
    created = []
    after = snapshot_product_fields(product)
    price_changes = []

    for field_name in TRACKED_PRODUCT_FIELDS:
        old_value = before.get(field_name)
        new_value = after.get(field_name)
        if old_value == new_value:
            continue
        if field_name in PRICE_FIELDS:
            label = Product._meta.get_field(field_name).verbose_name.capitalize()
            price_changes.append((label, old_value, new_value))

        action = InventoryActivityLog.Action.PRODUCT_UPDATED
        if field_name == "is_active" and old_value is True and new_value is False:
            action = InventoryActivityLog.Action.PRODUCT_DEACTIVATED

        created.append(
            record_activity(
                user=user,
                action=action,
                product=product,
                field_name=field_name,
                previous_value=_display_value(field_name, old_value),
                new_value=_display_value(field_name, new_value),
                request=request,
            )
        )
        if action == InventoryActivityLog.Action.PRODUCT_DEACTIVATED:
            from apps.notifications.services import product_deactivated

            product_deactivated(product, user)
    if price_changes:
        from apps.notifications.services import product_prices_changed

        product_prices_changed(product, user, price_changes)
    return created
