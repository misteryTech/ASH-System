from django.contrib import admin

from .models import Customer, Sale, SaleItem


class SaleItemInline(admin.TabularInline):
    model = SaleItem
    extra = 0
    can_delete = False
    readonly_fields = ["product", "product_name", "sku", "quantity", "unit_price", "line_total", "cost_total"]

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    """View-only: sales are created at the POS, which also moves the stock."""

    list_display = ["receipt_number", "created_at", "cashier_name", "payment_method", "item_count", "total"]
    list_filter = ["payment_method"]
    search_fields = ["receipt_number", "cashier_name", "items__product_name"]
    date_hierarchy = "created_at"
    inlines = [SaleItemInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ["name", "phone", "email", "is_vip", "discount_percent", "is_active"]
    list_filter = ["is_vip", "is_active"]
    search_fields = ["name", "phone", "email"]
