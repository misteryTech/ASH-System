import calendar
from datetime import date

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, DateField, DateTimeField, DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import Cast, Coalesce
from django.forms import model_to_dict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.http import Http404, HttpResponse, JsonResponse
from django.utils import timezone

from apps.dates import parse_date
from apps.accounts.models import User
from apps.accounts.permissions import Permission, has_full_access, permission_required, user_can
from apps.notifications import services as notify

from .forms import (
    QUICK_ADD_FORMS,
    SHARED_PRODUCT_FIELDS,
    BrandForm,
    CategoryForm,
    LocationForm,
    ManufacturerForm,
    ProductForm,
    ProductImageForm,
    ProductImagesForm,
    SpecificationFormSet,
    StockAddForm,
    SupplierForm,
    VariationFormSet,
    VariationPhotoForm,
    MainProductForm,
)
from .models import (
    MAX_PRODUCT_IMAGES,
    BatchConsumption,
    Brand,
    Category,
    InventoryActivityLog,
    Manufacturer,
    Product,
    ProductAttribute,
    ProductImage,
    ProductVariationGroup,
    StockBatch,
    StorageLocation,
    Supplier,
    sorted_images,
)
from .permissions import (
    incoming_stock_view_required,
    inventory_log_view_required,
    inventory_manage_required,
    inventory_view_required,
)
from .reporting import format_period_label, get_quick_range, month_range
from .services import (
    PRICE_FIELDS,
    convert_to_variation,
    find_possible_duplicates,
    find_registered,
    find_same_name,
    generate_sku,
    main_picture,
    product_rows,
    get_image_slots,
    record_activity,
    record_product_field_changes,
    rename_main_product,
    reusable_variations,
    save_product_images,
    save_product_with_price_history,
    save_specifications,
    set_variation_photo,
    sync_variation_names,
    variation_key,
    variation_labels,
    snapshot_product_fields,
    update_main_product,
)
from .stock_fifo import FIFO_ORDER, receive_stock
from .catalog import old_physical_details
from . import trash
from .cost_monitor import cost_monitor_counts, cost_monitor_rows, inventory_value, stock_cost_summary
from .permissions import cost_monitor_view_required
from . import label_printing
from .utils import barcode_value_for, generate_barcode_png, label_barcode_value, split_label_code


def _local_created_date():
    """created_at as a local calendar date, without needing MySQL time-zone tables.

    TruncDate on a DateTimeField uses CONVERT_TZ (which silently returns NULL
    when MySQL's time-zone tables aren't loaded) whenever TIME_ZONE isn't UTC.
    Shifting by the zone's UTC offset and casting to DATE gives the same
    result for zones without daylight saving, such as Asia/Manila.
    """
    offset = timezone.localtime().utcoffset()
    return Cast(
        ExpressionWrapper(F("created_at") + offset, output_field=DateTimeField()),
        DateField(),
    )


# ---------- Lookup CRUD helpers (Category / Brand / Manufacturer / Supplier) ----------
# Shared logic for the four simple lookup tables so each concrete view below
# stays a thin, named wrapper (keeps named URLs / templates per model while
# avoiding four copies of identical list/edit/toggle logic).


def _lookup_list(request, model, form_class, template_name, url_name):
    query = request.GET.get("q", "").strip()
    items = model.objects.all()
    if query:
        items = items.filter(name__icontains=query)

    if request.method == "POST":
        form = form_class(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, f"{model._meta.verbose_name} created successfully.")
            return redirect(url_name)
        messages.error(request, "Please correct the errors below.")
    else:
        form = form_class()

    return render(request, template_name, {"items": items, "form": form, "query": query})


def _lookup_edit(request, model, form_class, pk, template_name, url_name):
    obj = get_object_or_404(model, pk=pk)
    if request.method == "POST":
        form = form_class(request.POST, instance=obj)
        if form.is_valid():
            form.save()
            messages.success(request, f"{model._meta.verbose_name} updated successfully.")
            return redirect(url_name)
        messages.error(request, "Please correct the errors below.")
    else:
        form = form_class(instance=obj)
    return render(request, template_name, {"form": form, "object": obj})


def _lookup_toggle(request, model, pk, url_name):
    obj = get_object_or_404(model, pk=pk)
    if request.method == "POST":
        obj.is_active = not obj.is_active
        obj.save(update_fields=["is_active"])
        status = "activated" if obj.is_active else "deactivated"
        messages.success(request, f"'{obj.name}' has been {status}.")
    return redirect(url_name)


@inventory_manage_required
def lookup_quick_add(request, kind):
    """Add a category, brand, manufacturer or supplier from the product form or
    the Receive Stock window without leaving the page. POST -> JSON {id, label}."""
    form_class = QUICK_ADD_FORMS.get(kind)
    if form_class is None:
        raise Http404
    if request.method != "POST":
        return JsonResponse({"error": "POST only."}, status=405)
    data = request.POST.copy()
    data["is_active"] = "on"
    form = form_class(data)
    if form.is_valid():
        obj = form.save()
        return JsonResponse({"id": obj.pk, "label": str(obj)}, status=201)

    # A deactivated record isn't in the dropdown, so say why the name is taken.
    model = form_class._meta.model
    same_name = {"normalized_name": form.instance.normalized_name, "is_active": False}
    if kind == "category":
        same_name["parent"] = form.instance.parent
    if form.instance.normalized_name and model.objects.filter(**same_name).exists():
        error = f"This {kind} already exists but is inactive. Activate it on the {model._meta.verbose_name_plural.title()} page."
    else:
        error = " ".join(e for errors in form.errors.values() for e in errors)
    return JsonResponse({"error": error}, status=400)


@inventory_manage_required
def category_list(request):
    return _lookup_list(request, Category, CategoryForm, "inventory/category_list.html", "inventory:category_list")


@inventory_manage_required
def category_edit(request, pk):
    return _lookup_edit(
        request, Category, CategoryForm, pk, "inventory/category_edit.html", "inventory:category_list"
    )


@inventory_manage_required
def category_toggle(request, pk):
    return _lookup_toggle(request, Category, pk, "inventory:category_list")


# ---------- Storage locations ----------


@inventory_manage_required
def location_list(request):
    query = request.GET.get("q", "").strip()
    items = StorageLocation.objects.annotate(
        product_count=Count("products", filter=Q(products__deleted_at=None), distinct=True),
        stock_on_hand=Sum("batches__quantity_remaining"),
    )
    if query:
        items = items.filter(Q(name__icontains=query) | Q(area__icontains=query))
    if request.method == "POST":
        form = LocationForm(request.POST)
        if form.is_valid():
            location = form.save()
            messages.success(request, f"Location '{location}' added.")
            return redirect("inventory:location_list")
        messages.error(request, "Please correct the errors below.")
    else:
        form = LocationForm()
    areas = StorageLocation.objects.exclude(area="").values_list("area", flat=True).distinct().order_by("area")
    return render(
        request,
        "inventory/location_list.html",
        {"items": items, "form": form, "query": query, "areas": list(areas)},
    )


@inventory_manage_required
def location_edit(request, pk):
    location = get_object_or_404(StorageLocation, pk=pk)
    form = LocationForm(request.POST or None, instance=location)
    if request.method == "POST":
        if form.is_valid():
            form.save()
            messages.success(request, f"Location '{location}' updated.")
            return redirect("inventory:location_list")
        messages.error(request, "Please correct the errors below.")
    products = location.products.filter(deleted_at=None).order_by("name")
    areas = StorageLocation.objects.exclude(area="").values_list("area", flat=True).distinct().order_by("area")
    return render(
        request,
        "inventory/location_edit.html",
        {"form": form, "object": location, "products": products, "areas": list(areas)},
    )


@inventory_manage_required
def location_toggle(request, pk):
    location = get_object_or_404(StorageLocation, pk=pk)
    if request.method == "POST":
        location.is_active = not location.is_active
        location.save(update_fields=["is_active", "updated_at"])
        messages.success(request, f"'{location}' has been {'activated' if location.is_active else 'deactivated'}.")
    return redirect("inventory:location_list")


@inventory_manage_required
def location_quick_add(request):
    """Add a location from the product form or the Receive Stock window
    without leaving the page. POST name (+ area) -> JSON {id, label}."""
    if request.method != "POST":
        return JsonResponse({"error": "POST only."}, status=405)
    form = LocationForm({"name": request.POST.get("name", ""), "area": request.POST.get("area", ""), "is_active": True})
    if not form.is_valid():
        errors = [e for field in form.errors.values() for e in field]
        return JsonResponse({"error": " ".join(errors) or "Could not add the location."}, status=400)
    location = form.save()
    return JsonResponse({"id": location.pk, "label": str(location)}, status=201)


@inventory_manage_required
def brand_list(request):
    return _lookup_list(request, Brand, BrandForm, "inventory/brand_list.html", "inventory:brand_list")


@inventory_manage_required
def brand_edit(request, pk):
    return _lookup_edit(request, Brand, BrandForm, pk, "inventory/brand_edit.html", "inventory:brand_list")


@inventory_manage_required
def brand_toggle(request, pk):
    return _lookup_toggle(request, Brand, pk, "inventory:brand_list")


@inventory_manage_required
def manufacturer_list(request):
    return _lookup_list(
        request, Manufacturer, ManufacturerForm, "inventory/manufacturer_list.html", "inventory:manufacturer_list"
    )


@inventory_manage_required
def manufacturer_edit(request, pk):
    return _lookup_edit(
        request, Manufacturer, ManufacturerForm, pk, "inventory/manufacturer_edit.html", "inventory:manufacturer_list"
    )


@inventory_manage_required
def manufacturer_toggle(request, pk):
    return _lookup_toggle(request, Manufacturer, pk, "inventory:manufacturer_list")


@inventory_manage_required
def supplier_list(request):
    return _lookup_list(request, Supplier, SupplierForm, "inventory/supplier_list.html", "inventory:supplier_list")


@inventory_manage_required
def supplier_edit(request, pk):
    return _lookup_edit(request, Supplier, SupplierForm, pk, "inventory/supplier_edit.html", "inventory:supplier_list")


@inventory_manage_required
def supplier_toggle(request, pk):
    return _lookup_toggle(request, Supplier, pk, "inventory:supplier_list")


# ---------- Products ----------


def _can_purge(request):
    """Deleting for good is for the Owner and Administrators."""
    return has_full_access(request.user) or request.user.is_owner


def _can_use_trash(request):
    return _can_purge(request) or user_can(request.user, Permission.INVENTORY_MANAGE, request)


@inventory_manage_required
def product_delete(request, pk):
    """Move a product to the Trash; with "whole", its main product with all variations."""
    product = get_object_or_404(Product.objects.select_related("variation_group"), pk=pk)
    if request.method != "POST":
        return redirect("inventory:product_detail", pk=pk)
    group = product.variation_group if request.POST.get("whole") else None
    moved = trash.move_to_trash(group.live_products if group else [product], request.user, request=request)
    name = f"{group.name}' and its {len(moved)} variation(s)" if group else f"{product.name}'"
    messages.success(request, f"'{name} moved to the Trash. You can restore it from there.")
    return redirect("inventory:product_list")


@inventory_view_required
def product_trash(request):
    if not _can_use_trash(request):
        raise PermissionDenied
    query = request.GET.get("q", "").strip()
    products = trash.trashed_products().select_related("category", "variation_group", "deleted_by").order_by("-deleted_at", "pk")
    if query:
        products = products.filter(Q(name__icontains=query) | Q(sku__icontains=query) | Q(barcode_number__icontains=query))
    return render(request, "inventory/product_trash.html", {
        "page_obj": Paginator(products, 25).get_page(request.GET.get("page")),
        "query": query,
        "can_purge": _can_purge(request),
    })


def _trash_action(request, action, done):
    """Run `action` for the clicked row ("only") or the ticked ones ("ids")."""
    if request.method == "POST":
        ids = [request.POST["only"]] if request.POST.get("only") else request.POST.getlist("ids")
        products = list(trash.trashed_products().filter(pk__in=[int(i) for i in ids if i.isdecimal()]).order_by("pk"))
        succeeded = []
        for product in products:
            try:
                action(product, request.user, request=request)
                succeeded.append(product.name)
            except trash.TrashError as exc:
                messages.error(request, str(exc))
        if succeeded:
            messages.success(request, f"'{succeeded[0]}' {done}." if len(succeeded) == 1 else f"{len(succeeded)} products {done}.")
        elif not products:
            messages.warning(request, "Select at least one product in the Trash.")
    return redirect("inventory:product_trash")


@inventory_view_required
def product_restore(request):
    if not _can_use_trash(request):
        raise PermissionDenied
    return _trash_action(request, trash.restore, "restored")


@inventory_view_required
def product_purge(request):
    if not _can_purge(request):
        raise PermissionDenied
    return _trash_action(request, trash.delete_permanently, "deleted permanently")


@inventory_view_required
def product_list(request):
    query, _ = split_label_code(request.GET.get("q", ""))  # a scanned label works as a search
    category_filter = request.GET.get("category", "").strip()
    status_filter = request.GET.get("status", "").strip()

    products = Product.objects.select_related("category", "brand", "manufacturer", "location", "updated_by", "variation_group").prefetch_related(
        "attribute_values__attribute", "variation_group__images"
    )
    if query:
        products = products.filter(
            Q(name__icontains=query)
            | Q(sku__icontains=query)
            | Q(barcode_number__icontains=query)
            | Q(part_number__icontains=query)
            | Q(oem_number__icontains=query)
            | Q(location__name__icontains=query)
            | Q(location__area__icontains=query)
        )
    if category_filter.isdecimal():
        products = products.filter(category_id=int(category_filter))
    if status_filter == "active":
        products = products.filter(is_active=True)
    elif status_filter == "inactive":
        products = products.filter(is_active=False)

    rows = product_rows(products, mark_matches=bool(query or status_filter))
    context = {
        "rows": rows,
        "variation_rows": [row for row in rows if row["group"]],
        "query": query,
        "category_filter": category_filter,
        "status_filter": status_filter,
        "categories": Category.objects.filter(is_active=True),
        "can_trash": _can_use_trash(request),
        "trash_count": trash.trashed_products().count(),
    }
    return render(request, "inventory/product_list.html", context)


@inventory_view_required
def low_stock_list(request):
    """Products at or below their reorder level, with a suggested order."""
    from .low_stock import low_stock_queryset, low_stock_rows

    query, _ = split_label_code(request.GET.get("q", ""))
    category_filter = request.GET.get("category", "").strip()
    show = request.GET.get("show", "").strip()
    products = low_stock_queryset()
    if query:
        products = products.filter(Q(name__icontains=query) | Q(sku__icontains=query) | Q(barcode_number__icontains=query))
    if category_filter.isdecimal():
        products = products.filter(category_id=int(category_filter))
    if show == "out":
        products = products.filter(quantity_on_hand=0)
    elif show == "low":
        products = products.filter(quantity_on_hand__gt=0)
    rows = low_stock_rows(products)
    all_low = low_stock_queryset()
    return render(request, "inventory/low_stock_list.html", {
        "rows": rows,
        "query": query,
        "category_filter": category_filter,
        "show": show,
        "categories": Category.objects.filter(is_active=True),
        "out_count": all_low.filter(quantity_on_hand=0).count(),
        "low_count": all_low.filter(quantity_on_hand__gt=0).count(),
    })


def _registered_variations(product):
    """Every registered variation of the product's item, newest first; a
    single product is the only one."""
    group = product.variation_group
    same_item = Product.objects.filter(variation_group=group) if group else Product.objects.filter(pk=product.pk)
    variations = list(
        same_item.select_related("manufacturer", "variation_group").prefetch_related("images").order_by("-pk")
    )
    for variation in variations:
        variation.picture = main_picture(variation)
    return variations


def _product_form_page(request, **context):
    context.setdefault("is_edit", False)
    context["spec_attributes"] = ProductAttribute.objects.filter(is_active=True)
    if not context["is_edit"]:
        source = context.get("variation_source")
        existing = source or context.get("registered")
        if existing:
            context["registered_variations"] = _registered_variations(existing)
        context["reusable_variations"] = reusable_variations(source.variation_group if source else None)
        context["variation_names"] = (
            Product.objects.exclude(variation_name="").order_by("variation_name")
            .values_list("variation_name", flat=True).distinct()
        )
    elif context["product"].variation_group:
        siblings = list(context["product"].variation_group.live_products.prefetch_related("images").order_by("pk"))
        for variation in siblings:
            variation.picture = main_picture(variation)
        context["siblings"] = siblings
    return render(request, "inventory/product_form.html", context)


def _specification_rows(product):
    return [
        {"attribute": spec.attribute.name, "value": spec.value}
        for spec in product.attribute_values.select_related("attribute").order_by("pk")
    ]


def _register_product(request, product, specs):
    """Save one new product with its specifications, log it and notify."""
    save_product_with_price_history(product, request.user)
    save_specifications(product, specs)
    record_activity(
        user=request.user, action=InventoryActivityLog.Action.PRODUCT_CREATED, product=product, request=request
    )
    notify.product_created(product, request.user)


def _main_name(product):
    return product.variation_group.name if product.variation_group else product.name


def _default_variation_name(product):
    """Suggested variation name for a single product that gets variations."""
    if product is None:
        return ""
    return product.country_of_origin or (product.manufacturer.name[:100] if product.manufacturer else "")


def _variation_products(base, variations):
    """[(row form, unsaved Product)] from the shared details + each row."""
    shared = {name: getattr(base, name) for name in SHARED_PRODUCT_FIELDS}
    products = []
    for row in variations.filled():
        data = row.cleaned_data
        products.append((row, Product(**{
            **shared,
            "name": Product.full_variation_name(base.name, data["variation"]),
            "variation_name": data["variation"],
            "country_of_origin": data["country_of_origin"],
            "manufacturer": data["manufacturer"],
            "unit_of_measurement": data["unit_of_measurement"] or Product.UnitOfMeasurement.PIECE,
            "sku": data["sku"],
            "barcode_number": data["barcode_number"],
            "part_number": data["part_number"],
            "cost_price": data["cost_price"],
            "selling_price": data["selling_price"],
            "reorder_level": data["reorder_level"] or 0,
            "location": data["location"],
        })))
    return products


def _register_variations(request, base, products, specs, images_form, source, existing_variation):
    """Save all variations or none. Returns the products, or None with the
    problem added to the row that caused it. `source` is the product they are
    added to; a single one becomes the variation `existing_variation`."""
    row = None
    try:
        with transaction.atomic():
            if source is None:
                group = ProductVariationGroup.objects.create(name=base.name)
                save_product_images(group, images_form)
            else:
                group = source.variation_group or convert_to_variation(source, existing_variation)
            registered = list(group.live_products.select_related("manufacturer"))
            keys = {variation_key(product) for product in registered}
            labels = variation_labels([product for _, product in products] + registered)
            for (row, product), label in zip(products, labels):
                if variation_key(product) in keys:
                    raise ValidationError(
                        "This variation is already registered with the same country and manufacturer. "
                        "Use Receive Stock to add stock to it."
                    )
                product.name = Product.full_variation_name(group.name, label)
                product.variation_group = group
                product.sku = product.sku or generate_sku(product.category, product.brand)
                _register_product(request, product, specs)
                if row.cleaned_data["image"]:
                    set_variation_photo(product, row.cleaned_data["image"])
            sync_variation_names(group, request.user, request=request)
    except ValidationError as exc:
        row.add_error(None, exc.messages)
        return None
    return [product for _, product in products]


@inventory_manage_required
def product_name_check(request):
    """Is this product name already registered? Returns the warning to show
    while it is typed (registration_checks.js), or nothing."""
    name = request.GET.get("name", "")
    category, brand = (
        model.objects.filter(pk=int(value)).first() if (value := request.GET.get(key, "")).isdecimal() else None
        for key, model in (("category", Category), ("brand", Brand))
    )
    registered = find_registered(name, category, brand) if name.strip() and category else None
    exact = registered is not None
    if not exact and name.strip():
        registered = find_same_name(name)
    if registered is None:
        return HttpResponse("")
    return render(request, "inventory/_same_name.html", {
        "registered": registered, "exact": exact, "name": _main_name(registered),
        "registered_variations": _registered_variations(registered),
    })


@inventory_manage_required
def product_create(request):
    """Register a single product, or several variations of one item at once.
    ?variation_of=<product> adds variations to that product instead; a single
    product then becomes a variation too."""
    source = None
    source_id = request.POST.get("variation_of") or request.GET.get("variation_of")
    if source_id:
        if not source_id.isdecimal():
            raise Http404
        source = get_object_or_404(Product.objects.select_related("variation_group", "manufacturer"), pk=source_id)
    with_variations = source is not None or request.POST.get("registration_type") == "variations"

    if request.method != "POST":
        initial, spec_rows = {}, []
        if source:
            initial = {**model_to_dict(source, fields=SHARED_PRODUCT_FIELDS), "name": _main_name(source)}
            spec_rows = _specification_rows(source)
        return _product_form_page(
            request,
            form=ProductForm(initial=initial),
            specs=SpecificationFormSet(prefix="spec", initial=spec_rows),
            variations=VariationFormSet(prefix="var"),
            images_form=ProductImagesForm(prefix="img"),
            with_variations=with_variations,
            variation_source=source,
            existing_variation=_default_variation_name(source),
        )

    form = ProductForm(request.POST, with_variations=with_variations)
    specs = SpecificationFormSet(request.POST, prefix="spec")
    images_form = ProductImagesForm(request.POST, request.FILES, prefix="img")
    variations = VariationFormSet(request.POST, request.FILES, prefix="var") if with_variations else VariationFormSet(prefix="var")
    possible_duplicates = None
    registered = None  # the same product, already registered
    existing_variation = request.POST.get("existing_variation", "").strip()[:100] or _default_variation_name(source)
    existing_error = ""

    # Check every part, so all problems show at once.
    checks = [form.is_valid(), specs.is_valid(), images_form.is_valid()]
    if with_variations:
        checks.append(variations.is_valid())
    if source and not source.variation_group and not existing_variation:
        existing_error = "Enter what makes the existing one different, e.g. its country."
        checks.append(False)
    if all(checks):
        base = form.save(commit=False)
        if source is None:
            registered = find_registered(base.name, base.category, base.brand)
            if registered and not with_variations and not registered.variation_group:
                registered = None  # two single products: only a warning, below
    if all(checks) and not registered:
        products = _variation_products(base, variations) if with_variations else [(None, base)]
        if not form.cleaned_data.get("confirm_duplicate"):
            found = {}
            for _, product in products:
                for match in find_possible_duplicates(product.name, product.category, product.brand):
                    if source is None or match.variation_group_id != source.variation_group_id:
                        found[match.pk] = match
            possible_duplicates = list(found.values())
        if not possible_duplicates and with_variations:
            saved = _register_variations(request, base, products, specs.rows(), images_form, source, existing_variation)
            if saved:
                messages.success(request, f"{len(saved)} variation(s) of '{_main_name(saved[0])}' created successfully.")
                return redirect("inventory:product_detail", pk=saved[0].pk)
        elif not possible_duplicates:
            with transaction.atomic():
                _register_product(request, base, specs.rows())
                save_product_images(base, images_form)
            messages.success(request, f"Product '{base.name}' created successfully.")
            return redirect("inventory:product_detail", pk=base.pk)

    if not possible_duplicates and not registered:
        messages.error(request, "Please correct the errors below.")
    return _product_form_page(
        request,
        form=form,
        specs=specs,
        variations=variations,
        images_form=images_form,
        possible_duplicates=possible_duplicates,
        registered=registered,
        existing_variation=existing_variation,
        existing_error=existing_error,
        with_variations=with_variations,
        variation_source=source,
    )


@inventory_manage_required
def product_edit(request, pk):
    product = get_object_or_404(Product.objects, pk=pk)
    group = product.variation_group
    # A variation shows the images of its main product, and its own single photo.
    current_images = get_image_slots(group or product)

    def photo_form(*data):
        return VariationPhotoForm(*data, prefix="photo", current_images=get_image_slots(product)) if group else None

    if request.method != "POST":
        return _product_form_page(
            request,
            form=ProductForm(instance=product),
            specs=SpecificationFormSet(prefix="spec", initial=_specification_rows(product)),
            images_form=ProductImagesForm(prefix="img", current_images=current_images),
            photo_form=photo_form(),
            is_edit=True,
            product=product,
        )

    price_snapshot = Product.objects.filter(pk=product.pk).values(*PRICE_FIELDS).first()
    field_snapshot = snapshot_product_fields(product)
    form = ProductForm(request.POST, instance=product)
    specs = SpecificationFormSet(request.POST, prefix="spec")
    images_form = ProductImagesForm(request.POST, request.FILES, prefix="img", current_images=current_images)
    photo = photo_form(request.POST, request.FILES)

    checks = [form.is_valid(), specs.is_valid(), images_form.is_valid()]
    if photo:
        checks.append(photo.is_valid())
    if all(checks):
        updated_product = form.save(commit=False)
        with transaction.atomic():
            save_product_with_price_history(updated_product, request.user, price_snapshot_before=price_snapshot)
            save_specifications(updated_product, specs.rows())
            save_product_images(group or updated_product, images_form)
            if photo:
                save_product_images(updated_product, photo)
            record_product_field_changes(updated_product, field_snapshot, request.user, request=request)
            if form.group:
                rename_main_product(form.group, form.main_name, request.user, request=request)
        messages.success(request, f"Product '{updated_product.name}' updated successfully.")
        return redirect("inventory:product_detail", pk=updated_product.pk)

    messages.error(request, "Please correct the errors below.")
    return _product_form_page(
        request, form=form, specs=specs, images_form=images_form, photo_form=photo, is_edit=True, product=product
    )


@inventory_manage_required
def main_product_edit(request, pk):
    """Edit what all variations share: name, category, brand, descriptions and
    the main images. `pk` is any of the variations."""
    product = get_object_or_404(Product.objects.select_related("variation_group"), pk=pk)
    group = product.variation_group
    if group is None:
        return redirect("inventory:product_edit", pk=pk)
    variations = list(
        group.live_products.select_related("category", "brand", "manufacturer").prefetch_related("images").order_by("pk")
    )
    posted = [request.POST, request.FILES] if request.method == "POST" else []
    form = MainProductForm(*posted[:1], group=group, variations=variations)
    images_form = ProductImagesForm(*posted, prefix="img", current_images=get_image_slots(group))

    if posted:
        if all([form.is_valid(), images_form.is_valid()]):
            try:
                with transaction.atomic():
                    update_main_product(
                        group, form.cleaned_data["name"], form.shared_changes(), request.user, request=request
                    )
                    save_product_images(group, images_form)
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                messages.success(request, f"Main product '{group.name}' updated for all its variations.")
                return redirect("inventory:product_detail", pk=pk)
        messages.error(request, "Please correct the errors below.")
    for variation in variations:
        variation.picture = main_picture(variation)
    return render(request, "inventory/main_product_form.html", {
        "form": form, "images_form": images_form, "group": group, "product": product, "siblings": variations,
    })


@inventory_view_required
def product_detail(request, pk):
    if (deleted := Product.all_objects.filter(pk=pk, deleted_at__isnull=False).first()) is not None:
        messages.info(request, f"'{deleted.name}' is in the Trash.")  # e.g. from an old link or the activity log
        return redirect("inventory:product_trash" if _can_use_trash(request) else "inventory:product_list")
    product = get_object_or_404(
        Product.objects.select_related("category", "brand", "manufacturer", "variation_group").prefetch_related(
            "images",
            "attribute_values__attribute",
            "supplier_links__supplier",
            "price_history__changed_by",
        ),
        pk=pk,
    )
    stock_history = product.activity_logs.filter(
        action__in=[InventoryActivityLog.Action.STOCK_ADDED, InventoryActivityLog.Action.STOCK_RECEIVED]
    ).annotate(effective_date=Coalesce("activity_date", _local_created_date())).order_by("-effective_date", "-created_at")[:20]

    batches = list(product.batches.select_related("supplier", "product", "location").order_by(*FIFO_ORDER))
    latest_batch = max(batches, key=lambda b: (b.created_at, b.id), default=None)

    # Just received? Offer to print that batch's labels right away.
    just_received = None
    received_id = request.GET.get("received", "")
    if received_id.isdecimal():
        just_received = next((b for b in batches if b.pk == int(received_id)), None)

    variations = []
    if product.variation_group:
        variations = list(product.variation_group.live_products.select_related("manufacturer").prefetch_related("images").order_by("pk"))
        for variation in variations:
            variation.picture = main_picture(variation)

    context = {
        "product": product,
        "image_form": ProductImageForm(),
        "max_images": MAX_PRODUCT_IMAGES,
        "stock_add_form": StockAddForm(
            initial={"date_received": date.today(), "unit_cost": product.cost_price}, product=product
        ),
        "stock_history": stock_history,
        "batches": batches,
        "cost_summary": stock_cost_summary(product),
        "previous_delivery_cost": latest_batch.unit_cost if latest_batch else None,
        "just_received": just_received,
        "old_details": old_physical_details(product),
        "variations": variations,
        "variation_photo": main_picture(product) if product.variation_group else None,
        "main_images": sorted_images(product.variation_group) if product.variation_group else [],
        "variations_stock": sum(v.quantity_on_hand for v in variations),
    }
    return render(request, "inventory/product_detail.html", context)


@inventory_manage_required
def product_add_stock(request, pk):
    """Receive Stock (kept at the old Add Stock URL): creates one FIFO batch."""
    product = get_object_or_404(Product.objects, pk=pk)
    if request.method == "POST":
        form = StockAddForm(request.POST, product=product)
        if form.is_valid():
            data = form.cleaned_data
            try:
                batch = receive_stock(
                    product=product,
                    quantity=data["quantity"],
                    unit_cost=data["unit_cost"],
                    date_received=data["date_received"],
                    supplier=data["supplier"],
                    invoice_number=data["invoice_number"],
                    expiry_date=data["expiry_date"],
                    remarks=data["remarks"],
                    location=data["location"],
                    set_product_location=data["set_product_location"],
                    payment_terms=data["payment_terms"],
                    due_date=data["due_date"],
                    user=request.user,
                    request=request,
                )
            except ValidationError as exc:
                for error in exc.messages:
                    messages.error(request, error)
            else:
                messages.success(
                    request,
                    f"Received {batch.quantity_received} unit(s) of '{product.name}' as batch "
                    f"{batch.batch_number} (dated {batch.date_received:%B %d, %Y}).",
                )
                return redirect(f"{reverse('inventory:product_detail', args=[pk])}?received={batch.pk}")
        else:
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, error)
    return redirect("inventory:product_detail", pk=pk)


@inventory_manage_required
def product_change_picture(request, pk):
    """Change a variation's main picture from the variations list. POST image -> JSON {url}."""
    product = get_object_or_404(Product.objects, pk=pk)
    if request.method != "POST":
        return JsonResponse({"error": "POST only."}, status=405)
    form = ProductImageForm(request.POST, request.FILES)
    if not form.is_valid():
        return JsonResponse({"error": " ".join(form.errors.get("image", []))}, status=400)
    set_variation_photo(product, form.cleaned_data["image"])
    return JsonResponse({"url": main_picture(product).image.url})


@inventory_manage_required
def product_image_upload(request, pk):
    product = get_object_or_404(Product.objects, pk=pk)
    if request.method == "POST":
        form = ProductImageForm(request.POST, request.FILES)
        if product.variation_group_id and form.is_valid():
            set_variation_photo(product, form.cleaned_data["image"])  # one photo only
            messages.success(request, "Image uploaded successfully.")
        elif product.images.count() >= MAX_PRODUCT_IMAGES:
            messages.error(
                request,
                f"A product can have at most {MAX_PRODUCT_IMAGES} images (1 main + "
                f"{MAX_PRODUCT_IMAGES - 1} optional). Delete one before uploading another.",
            )
        elif form.is_valid():
            is_first = not product.images.exists()
            image = ProductImage.objects.create(
                product=product,
                image=form.cleaned_data["image"],
                is_primary=is_first or form.cleaned_data["is_primary"],
            )
            if image.is_primary:
                product.images.exclude(pk=image.pk).update(is_primary=False)
            messages.success(request, "Image uploaded successfully.")
        else:
            for error in form.errors.get("image", []):
                messages.error(request, error)
    return redirect("inventory:product_detail", pk=pk)


@inventory_manage_required
def product_image_delete(request, pk, image_id):
    product = get_object_or_404(Product.objects, pk=pk)
    image = get_object_or_404(ProductImage, pk=image_id, product=product)
    if request.method == "POST":
        was_primary = image.is_primary
        image.delete()
        if was_primary:
            next_image = product.images.first()
            if next_image:
                next_image.is_primary = True
                next_image.save(update_fields=["is_primary"])
        messages.success(request, "Image deleted successfully.")
    return redirect("inventory:product_detail", pk=pk)


@inventory_manage_required
def product_image_set_primary(request, pk, image_id):
    product = get_object_or_404(Product.objects, pk=pk)
    image = get_object_or_404(ProductImage, pk=image_id, product=product)
    if request.method == "POST":
        product.images.exclude(pk=image.pk).update(is_primary=False)
        image.is_primary = True
        image.save(update_fields=["is_primary"])
        messages.success(request, "Primary image updated.")
    return redirect("inventory:product_detail", pk=pk)


# ---------- Barcodes ----------


@inventory_view_required
def product_barcode_image(request, pk):
    product = get_object_or_404(Product, pk=pk)
    # ?label=1 -> the printed-label barcode, which also carries today's
    # selling price so the POS can spot labels printed before a price change.
    value = label_barcode_value(product) if request.GET.get("label") else barcode_value_for(product)
    png_bytes = generate_barcode_png(value)
    return HttpResponse(png_bytes, content_type="image/png")


PER_BATCH_ONLY = (
    "Labels are printed per batch now, so each sticker shows the price and batch of the stock it is on. "
    "Print them from the product's Batches tab or from Incoming Stock."
)


@inventory_view_required
def product_barcode_print(request, pk):
    # Old links/bookmarks: product-wide label printing was replaced by batch labels.
    messages.info(request, PER_BATCH_ONLY)
    return redirect("inventory:product_detail", pk=pk)


@inventory_view_required
def barcode_bulk_select(request):
    messages.info(request, PER_BATCH_ONLY)
    return redirect("inventory:stock_incoming_list")


@inventory_view_required
def barcode_bulk_print(request):
    messages.info(request, PER_BATCH_ONLY)
    return redirect("inventory:stock_incoming_list")


# ---------- Inventory Activity Log (Administrator / Owner monitoring) ----------


@inventory_log_view_required
def activity_log_list(request):
    # effective_date: the business date an activity pertains to (e.g. the
    # date stock was actually received, possibly backdated) when set, else
    # the date the log row was created — so date/week/month filtering means
    # "what happened this month," not "what got typed into the system this
    # month."
    logs = InventoryActivityLog.objects.select_related("user", "product").annotate(
        effective_date=Coalesce("activity_date", _local_created_date())
    )

    quick = request.GET.get("quick", "").strip()
    date_from_raw = request.GET.get("date_from", "").strip()
    date_to_raw = request.GET.get("date_to", "").strip()
    month_raw = request.GET.get("month", "").strip()
    year_raw = request.GET.get("year", "").strip()
    user_id = request.GET.get("user", "").strip()
    action = request.GET.get("action", "").strip()
    query, _ = split_label_code(request.GET.get("q", ""))

    date_from = date_to = None
    period_mode = "all"

    if quick and quick in {"today", "yesterday", "this_week", "last_week", "this_month", "last_month", "this_year"}:
        date_from, date_to = get_quick_range(quick)
        period_mode = quick
    elif month_raw and year_raw:
        try:
            date_from, date_to = month_range(int(year_raw), int(month_raw))
            period_mode = "month"
        except (ValueError, TypeError):
            pass
    elif date_from_raw or date_to_raw:
        date_from = parse_date(date_from_raw) if date_from_raw else None
        date_to = parse_date(date_to_raw) if date_to_raw else None
        period_mode = "custom"

    if date_from:
        logs = logs.filter(effective_date__gte=date_from)
    if date_to:
        logs = logs.filter(effective_date__lte=date_to)
    if not user_id.isdecimal():
        user_id = ""
    if user_id:
        logs = logs.filter(user_id=user_id)
    if action:
        logs = logs.filter(action=action)
    if query:
        logs = logs.filter(
            Q(product_name_snapshot__icontains=query)
            | Q(sku_snapshot__icontains=query)
            | Q(barcode_snapshot__icontains=query)
            | Q(product__part_number__icontains=query)
            | Q(product__oem_number__icontains=query)
            | Q(remarks__icontains=query)  # e.g. "Stock Room": where stock was fetched from
        )

    logs = logs.order_by("-effective_date", "-created_at")

    stats = logs.aggregate(
        total_activities=Count("id"),
        products_added=Count("id", filter=Q(action=InventoryActivityLog.Action.PRODUCT_CREATED)),
        products_updated=Count(
            "id",
            filter=Q(action__in=[
                InventoryActivityLog.Action.PRODUCT_UPDATED,
                InventoryActivityLog.Action.PRODUCT_DEACTIVATED,
            ]),
        ),
        stock_received=Count(
            "id",
            filter=Q(action__in=[
                InventoryActivityLog.Action.STOCK_RECEIVED,
                InventoryActivityLog.Action.STOCK_ADDED,
            ]),
        ),
        stock_adjustments=Count("id", filter=Q(action=InventoryActivityLog.Action.STOCK_ADJUSTED)),
        shipments_received=Count("id", filter=Q(action=InventoryActivityLog.Action.SHIPMENT_RECEIVED)),
    )

    user_summary = (
        logs.filter(user__role=User.Roles.INVENTORY)
        .values("user_id", "user__first_name", "user__last_name", "user__username")
        .annotate(
            products_added=Count("id", filter=Q(action=InventoryActivityLog.Action.PRODUCT_CREATED)),
            stock_received=Count(
                "id",
                filter=Q(action__in=[
                    InventoryActivityLog.Action.STOCK_RECEIVED,
                    InventoryActivityLog.Action.STOCK_ADDED,
                ]),
            ),
            adjustments=Count("id", filter=Q(action=InventoryActivityLog.Action.STOCK_ADJUSTED)),
            total_activities=Count("id"),
        )
        .order_by("-total_activities")
    )

    paginator = Paginator(logs, 25)
    page_obj = paginator.get_page(request.GET.get("page"))

    all_effective_dates = InventoryActivityLog.objects.annotate(
        effective_date=Coalesce("activity_date", _local_created_date())
    ).values_list("effective_date", flat=True)
    years_with_logs = sorted(
        {d.year for d in all_effective_dates if d} | {date.today().year},
        reverse=True,
    )
    inventory_users = User.objects.filter(role=User.Roles.INVENTORY).order_by("first_name", "username")
    selected_user_obj = inventory_users.filter(pk=user_id).first() if user_id else None
    selected_action_label = dict(InventoryActivityLog.Action.choices).get(action, action)

    context = {
        "page_obj": page_obj,
        "stats": stats,
        "user_summary": user_summary,
        "inventory_users": inventory_users,
        "selected_user_obj": selected_user_obj,
        "selected_action_label": selected_action_label,
        "actions": InventoryActivityLog.Action.choices,
        "years": years_with_logs,
        "months": list(enumerate(calendar.month_name))[1:],
        "query": query,
        "selected_user": user_id,
        "selected_action": action,
        "selected_quick": quick,
        "selected_month": month_raw,
        "selected_year": year_raw,
        "date_from": date_from_raw,
        "date_to": date_to_raw,
        "period_mode": period_mode,
        "period_label": format_period_label(date_from, date_to),
        "results_count": stats["total_activities"],
    }
    return render(request, "inventory/activity_log_list.html", context)


# ---------- Incoming Stock Log (FIFO batches) ----------

INCOMING_QUICK_PERIODS = {"today", "this_week", "this_month"}
BATCH_TOTAL_COST = ExpressionWrapper(
    F("quantity_received") * F("unit_cost"), output_field=DecimalField(max_digits=18, decimal_places=2)
)


@incoming_stock_view_required
def stock_incoming_list(request):
    batches = StockBatch.objects.select_related("product", "supplier", "received_by", "location")

    query, _ = split_label_code(request.GET.get("q", ""))
    supplier_id = request.GET.get("supplier", "").strip()
    status = request.GET.get("status", "").strip()
    quick = request.GET.get("quick", "").strip()
    date_from_raw = request.GET.get("date_from", "").strip()
    date_to_raw = request.GET.get("date_to", "").strip()

    if quick in INCOMING_QUICK_PERIODS:
        date_from, date_to = get_quick_range(quick)
    else:
        quick = ""
        date_from = parse_date(date_from_raw) if date_from_raw else None
        date_to = parse_date(date_to_raw) if date_to_raw else None

    if query:
        batches = batches.filter(
            Q(product__name__icontains=query)
            | Q(product__sku__icontains=query)
            | Q(batch_number__icontains=query)
            | Q(invoice_number__icontains=query)
        )
    if not supplier_id.isdecimal():
        supplier_id = ""
    if supplier_id:
        batches = batches.filter(supplier_id=supplier_id)
    if status == "open":
        batches = batches.filter(quantity_remaining__gt=0)
    elif status == "depleted":
        batches = batches.filter(quantity_remaining=0)
    else:
        status = ""
    if date_from:
        batches = batches.filter(date_received__gte=date_from)
    if date_to:
        batches = batches.filter(date_received__lte=date_to)

    stats = batches.aggregate(
        batch_count=Count("id"),
        units_received=Coalesce(Sum("quantity_received"), 0),
        total_cost=Sum(BATCH_TOTAL_COST),
        open_batches=Count("id", filter=Q(quantity_remaining__gt=0)),
    )

    batches = batches.order_by("-date_received", "-created_at", "-id")
    page_obj = Paginator(batches, 25).get_page(request.GET.get("page"))

    context = {
        "page_obj": page_obj,
        "stats": stats,
        "suppliers": Supplier.objects.order_by("name"),
        "query": query,
        "selected_supplier": supplier_id,
        "selected_status": status,
        "selected_quick": quick,
        "date_from": date_from_raw if not quick else "",
        "date_to": date_to_raw if not quick else "",
        "period_label": format_period_label(date_from, date_to),
    }
    return render(request, "inventory/stock_incoming_list.html", context)


@incoming_stock_view_required
def stock_batch_detail(request, pk):
    batch = get_object_or_404(
        StockBatch.objects.select_related("product", "supplier", "received_by", "location"), pk=pk
    )
    consumptions = batch.consumptions.select_related("created_by").order_by("-created_at", "-id")
    return render(
        request,
        "inventory/stock_batch_detail.html",
        {
            "batch": batch,
            "consumptions": consumptions,
            "labels": label_printing.label_history(batch),
            # ?labels=1 (from the product page / Incoming Stock) opens the Labels window.
            "open_labels": request.GET.get("labels") == "1",
        },
    )


# ---------- Per-batch labels ----------
# Rules (one label per unit received, price fixed per batch, reprints by
# permission with a reason) live in label_printing.py.


@incoming_stock_view_required
def stock_batch_barcode_image(request, pk):
    """The label barcode of a batch: product code + the batch's printed price."""
    batch = get_object_or_404(StockBatch.objects.select_related("product"), pk=pk)
    png_bytes = generate_barcode_png(label_barcode_value(batch.product, batch.printed_price))
    return HttpResponse(png_bytes, content_type="image/png")


@incoming_stock_view_required
def stock_batch_labels_print(request, pk):
    if request.method != "POST":
        return redirect("inventory:stock_batch_detail", pk=pk)
    get_object_or_404(StockBatch, pk=pk)
    try:
        labels = label_printing.print_batch_labels(pk, request.POST.get("qty"), user=request.user, request=request)
    except label_printing.LabelPrintError as exc:
        messages.error(request, str(exc))
        return redirect("inventory:stock_batch_detail", pk=pk)
    return render(request, "inventory/barcode_print.html", {"labels": labels})


@permission_required(Permission.LABELS_REPRINT)
def stock_batch_labels_reprint(request, pk):
    if request.method != "POST":
        return redirect("inventory:stock_batch_detail", pk=pk)
    get_object_or_404(StockBatch, pk=pk)
    try:
        labels = label_printing.reprint_batch_labels(
            pk,
            request.POST.get("qty"),
            reason=request.POST.get("reason", ""),
            use_current_price=request.POST.get("price") == "current",
            user=request.user,
            request=request,
        )
    except label_printing.LabelPrintError as exc:
        messages.error(request, str(exc))
        return redirect("inventory:stock_batch_detail", pk=pk)
    return render(request, "inventory/barcode_print.html", {"labels": labels})


# ---------- Cost Monitor (Administrator / Owner) ----------

COST_MONITOR_VIEWS = {
    "": ("Needs Attention", lambda r: r["change"] in ("HIGHER", "LOWER") or r["low_margin"]),
    "up": ("Cost Went Up", lambda r: r["change"] == "HIGHER"),
    "down": ("Cost Went Down", lambda r: r["change"] == "LOWER"),
    "low_margin": ("Low Margin", lambda r: r["low_margin"]),
    "all": ("All Products", lambda r: True),
}


@cost_monitor_view_required
def cost_monitor(request):
    from .cost_monitor import low_margin_threshold

    show = request.GET.get("show", "")
    if show not in COST_MONITOR_VIEWS:
        show = ""
    query = request.GET.get("q", "").strip().lower()

    all_rows = cost_monitor_rows()
    label, keep = COST_MONITOR_VIEWS[show]
    rows = [r for r in all_rows if keep(r)]
    if query:
        rows = [r for r in rows if query in r["product"].name.lower() or query in r["product"].sku.lower()]

    context = {
        "rows": rows,
        "counts": cost_monitor_counts(all_rows),
        "inventory_value": inventory_value(),
        "show": show,
        "show_label": label,
        "views": [(key, name) for key, (name, _) in COST_MONITOR_VIEWS.items()],
        "query": request.GET.get("q", "").strip(),
        "threshold": low_margin_threshold(),
    }
    return render(request, "inventory/cost_monitor.html", context)


# ---------- Stock by location (read-only, for the Owner and managers) ----------


@incoming_stock_view_required
def locations_overview(request):
    """Where the stock on hand is: units of each product in each location,
    grouped by area, plus the latest units fetched from each location.
    Built from the open batches (each delivery remembers where it was put)."""
    from decimal import Decimal

    from apps.accounts.permissions import Permission, user_can

    area = request.GET.get("area", "").strip()
    query, _ = split_label_code(request.GET.get("q", ""))
    show_cost = user_can(request.user, Permission.COST_MONITOR_VIEW, request)

    batches = StockBatch.objects.filter(quantity_remaining__gt=0, product__is_active=True)
    if area == "__none__":
        batches = batches.filter(location__isnull=True)
    elif area:
        batches = batches.filter(location__area=area)
    if query:
        batches = batches.filter(
            Q(product__name__icontains=query) | Q(product__sku__icontains=query)
            | Q(location__name__icontains=query) | Q(location__area__icontains=query)
        )
    rows = (
        batches.values(
            "location_id", "location__area", "location__name",
            "product_id", "product__name", "product__sku", "product__reorder_level", "product__quantity_on_hand",
        )
        .annotate(
            units=Sum("quantity_remaining"),
            value=Sum(ExpressionWrapper(F("quantity_remaining") * F("unit_cost"), output_field=DecimalField())),
            batch_count=Count("id"),
        )
        .order_by("location__area", "location__name", "product__name")
    )

    places, areas = {}, {}
    for row in rows:
        key = row["location_id"]
        area_name = row["location__area"] or ("" if key else "Not placed")
        place = places.setdefault(key, {
            "id": key,
            "area": area_name,
            "name": row["location__name"] or "Location not set",
            "products": [],
            "units": 0,
            "value": Decimal("0"),
        })
        place["products"].append({
            "id": row["product_id"],
            "name": row["product__name"],
            "sku": row["product__sku"],
            "units": row["units"],
            "value": row["value"] or Decimal("0"),
            "batches": row["batch_count"],
            "total_on_hand": row["product__quantity_on_hand"],
            "low": row["product__quantity_on_hand"] <= row["product__reorder_level"],
        })
        place["units"] += row["units"]
        place["value"] += row["value"] or Decimal("0")
        summary = areas.setdefault(area_name or "No area", {"name": area_name or "No area", "units": 0, "value": Decimal("0"), "places": 0, "products": set()})
        summary["units"] += row["units"]
        summary["value"] += row["value"] or Decimal("0")
        summary["products"].add(row["product_id"])
    for place in places.values():
        areas[place["area"] or "No area"]["places"] += 1
    area_cards = [
        {**a, "products": len(a["products"])} for a in sorted(areas.values(), key=lambda a: (a["name"] == "Not placed", a["name"]))
    ]
    # Unplaced stock last, so it stands out as something to fix.
    place_list = sorted(places.values(), key=lambda p: (p["id"] is None, p["area"], p["name"]))

    fetched = (
        BatchConsumption.objects.select_related("product", "created_by")
        .exclude(location_name="")
        .order_by("-created_at", "-id")
    )
    if area and area != "__none__":
        fetched = fetched.filter(location_name__startswith=f"{area} ·")
    recent_fetches = list(fetched[:15])

    all_areas = list(
        StorageLocation.objects.exclude(area="").values_list("area", flat=True).distinct().order_by("area")
    )
    return render(
        request,
        "inventory/locations_overview.html",
        {
            "places": place_list,
            "area_cards": area_cards,
            "recent_fetches": recent_fetches,
            "all_areas": all_areas,
            "area": area,
            "query": query,
            "show_cost": show_cost,
            "total_units": sum(p["units"] for p in place_list),
        },
    )
