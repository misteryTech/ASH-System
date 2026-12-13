from django.contrib import admin

from .models import Account, CashClosing, Expense, JournalEntry, JournalLine, SupplierBill, SupplierPayment


class ReadOnlyAdmin(admin.ModelAdmin):
    """View-only: the books are changed only through the Accounting pages,
    which enforce balancing, closed periods and reversals."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class JournalLineInline(admin.TabularInline):
    model = JournalLine
    extra = 0
    readonly_fields = ["account", "debit", "credit", "memo"]

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(JournalEntry)
class JournalEntryAdmin(ReadOnlyAdmin):
    list_display = ["entry_number", "date", "description", "source_type", "status"]
    list_filter = ["status", "source_type"]
    search_fields = ["entry_number", "description"]
    date_hierarchy = "date"
    inlines = [JournalLineInline]


@admin.register(Account)
class AccountAdmin(ReadOnlyAdmin):
    list_display = ["code", "name", "type", "normal_balance", "is_active", "is_system"]


admin.site.register([Expense, SupplierBill, SupplierPayment, CashClosing], ReadOnlyAdmin)
