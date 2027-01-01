from django.contrib import admin

from .models import (
    BatchConsumption,
    Brand,
    Category,
    InventoryActivityLog,
    Manufacturer,
    Product,
    ProductAttribute,
    ProductAttributeValue,
    ProductVariationGroup,
    VariationGroupImage,
    ProductCompatibility,
    ProductImage,
    ProductPriceHistory,
    ProductSupplier,
    StockBatch,
    Supplier,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    """View-only in Django admin: stock batches and consumptions may only be
    created or changed through stock_fifo.py, so nobody can bypass FIFO."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StockBatch)
class StockBatchAdmin(ReadOnlyAdmin):
    list_display = [
        "batch_number", "product", "supplier", "date_received", "quantity_received",
        "quantity_remaining", "unit_cost", "is_opening_balance", "received_by",
    ]
    list_filter = ["is_opening_balance", "supplier"]
    search_fields = ["batch_number", "invoice_number", "product__name", "product__sku"]
    date_hierarchy = "date_received"


@admin.register(BatchConsumption)
class BatchConsumptionAdmin(ReadOnlyAdmin):
    list_display = ["created_at", "batch", "product", "movement_type", "quantity", "unit_cost", "reference", "created_by"]
    list_filter = ["created_at", "movement_type"]
    search_fields = ["batch__batch_number", "product__name", "product__sku", "reference"]


class ProductImageInline(admin.TabularInline):
    model = ProductImage
    extra = 1


class ProductCompatibilityInline(admin.TabularInline):
    model = ProductCompatibility
    extra = 0


class ProductAttributeValueInline(admin.TabularInline):
    model = ProductAttributeValue
    extra = 0


class ProductSupplierInline(admin.TabularInline):
    model = ProductSupplier
    extra = 0


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ["sku", "name", "category", "brand", "selling_price", "is_active"]
    list_filter = ["category", "brand", "is_active"]
    search_fields = ["sku", "name", "barcode_number", "part_number", "oem_number"]
    inlines = [ProductImageInline, ProductCompatibilityInline, ProductAttributeValueInline, ProductSupplierInline]
    readonly_fields = ["quantity_on_hand"]  # only stock_fifo.py changes stock

    def get_queryset(self, request):
        return Product.objects.order_by("-created_at")  # without the Trash

    def has_delete_permission(self, request, obj=None):
        return False  # products are deleted through the Trash (trash.py)


class VariationGroupImageInline(admin.TabularInline):
    model = VariationGroupImage
    extra = 0


@admin.register(ProductVariationGroup)
class ProductVariationGroupAdmin(admin.ModelAdmin):
    inlines = [VariationGroupImageInline]

    def has_delete_permission(self, request, obj=None):
        return False  # its variations would lose their main product

    list_display = ["name", "created_at"]
    search_fields = ["name"]


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "parent", "is_active"]
    search_fields = ["name"]


@admin.register(Brand)
class BrandAdmin(admin.ModelAdmin):
    list_display = ["name", "is_active"]
    search_fields = ["name"]


@admin.register(Manufacturer)
class ManufacturerAdmin(admin.ModelAdmin):
    list_display = ["name", "country", "is_active"]
    search_fields = ["name"]


@admin.register(Supplier)
class SupplierAdmin(admin.ModelAdmin):
    list_display = ["name", "contact_person", "contact_number", "is_active"]
    search_fields = ["name"]


@admin.register(ProductAttribute)
class ProductAttributeAdmin(admin.ModelAdmin):
    list_display = ["name", "data_type", "unit", "is_active"]
    search_fields = ["name"]


@admin.register(ProductPriceHistory)
class ProductPriceHistoryAdmin(admin.ModelAdmin):
    list_display = ["product", "field_name", "old_price", "new_price", "changed_by", "changed_at"]
    list_filter = ["field_name"]


@admin.register(InventoryActivityLog)
class InventoryActivityLogAdmin(admin.ModelAdmin):
    """Read-only in the Django admin — this is an audit trail, not editable
    data. No add/change/delete, even for superusers."""

    list_display = ["created_at", "user", "action", "product_name_snapshot", "sku_snapshot", "quantity_changed"]
    list_filter = ["created_at", "action"]
    search_fields = ["product_name_snapshot", "sku_snapshot", "barcode_snapshot"]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
