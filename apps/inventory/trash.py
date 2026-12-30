"""Deleting products: first to the Trash, from which they can be restored or
deleted permanently.

A product in the Trash is inactive and left out of Product.objects, so no page
sells or lists it. Its sales, stock batches and journal entries are untouched.
Products with such records can't be deleted permanently (the foreign keys are
PROTECT): receipts, returns and the books still need them."""

from django.db import transaction
from django.db.models import Exists, OuterRef, ProtectedError, Q
from django.utils import timezone

from .models import (
    BatchConsumption,
    InventoryActivityLog,
    Product,
    ProductImage,
    StockBatch,
    VariationGroupImage,
)
from .services import find_registered, record_activity, sync_variation_names, variation_key

Action = InventoryActivityLog.Action


class TrashError(Exception):
    """Why a product can't be restored or deleted; the message is for users."""


def _sync_names(groups, user, request):
    # "Red (Japan)" is just "Red" while no other "Red" is left, and back.
    for group in {g.pk: g for g in groups if g}.values():
        sync_variation_names(group, user, request=request)


@transaction.atomic
def move_to_trash(products, user, request=None):
    """Returns the products moved."""
    ids = [p.pk for p in products]
    moved = list(Product.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    for product in moved:
        product.active_before_delete = product.is_active
        product.is_active = False
        product.deleted_at = timezone.now()
        product.deleted_by = user
        product.save(update_fields=["active_before_delete", "is_active", "deleted_at", "deleted_by", "updated_at"])
        record_activity(user=user, action=Action.PRODUCT_DELETED, product=product, request=request)
    _sync_names([p.variation_group for p in moved], user, request)
    return moved


def trashed_products():
    """Products in the Trash, latest first, with .has_records when they can't
    be deleted permanently."""
    from apps.sales.models import CounterOrderItem, SaleItem, SaleReturnItem  # sales imports inventory

    records = Q()
    for model in (StockBatch, BatchConsumption, SaleItem, SaleReturnItem, CounterOrderItem):
        records |= Q(Exists(model.objects.filter(product=OuterRef("pk"))))
    return Product.all_objects.filter(deleted_at__isnull=False).annotate(has_records=records)


@transaction.atomic
def restore(product, user, request=None):
    """Bring a product back as it was. Raises TrashError if it has been
    registered again in the meantime."""
    product = Product.all_objects.select_for_update().get(pk=product.pk)
    if product.deleted_at is None:
        return product
    group = product.variation_group
    name = group.name if group else product.name
    if group and variation_key(product) in {variation_key(v) for v in group.live_products}:
        raise TrashError(f"'{product.name}' can't be restored: this variation has been registered again.")
    if not (group and group.live_products.exists()) and find_registered(
        name, product.category, product.brand, exclude_group=group
    ):
        raise TrashError(f"'{product.name}' can't be restored: '{name}' has been registered again.")
    product.is_active = product.active_before_delete
    product.deleted_at = product.deleted_by = None
    product.save(update_fields=["is_active", "deleted_at", "deleted_by", "updated_at"])
    record_activity(user=user, action=Action.PRODUCT_RESTORED, product=product, request=request)
    _sync_names([group], user, request)
    return product


def _delete_unused_files(images):
    """Delete picture files no other record uses."""
    for storage, name in images:
        if not any(model.objects.filter(image=name).exists() for model in (ProductImage, VariationGroupImage)):
            storage.delete(name)


def delete_permanently(product, user, request=None):
    """Remove a product in the Trash for good, and its main product with the
    last variation. Raises TrashError when other records need it."""
    try:
        with transaction.atomic():
            product = Product.all_objects.select_for_update().get(pk=product.pk, deleted_at__isnull=False)
            group = product.variation_group
            files = [(i.image.storage, i.image.name) for i in product.images.all()]
            # The log keeps the name and SKU after the product is gone.
            record_activity(user=user, action=Action.PRODUCT_PURGED, product=product, request=request)
            product.delete()
            if group and not group.products.exists():
                files += [(i.image.storage, i.image.name) for i in group.images.all()]
                group.delete()
            transaction.on_commit(lambda: _delete_unused_files(files))
    except ProtectedError:
        raise TrashError(
            f"'{product.name}' can't be deleted permanently: it has sales, orders or stock records. It stays in the Trash."
        )
