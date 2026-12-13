"""Role permissions that Administrators can adjust (Roles & Permissions page).

- The Administrator role (and superusers) always have every permission; its
  column is not editable, so nobody can lock the system out.
- User management, password requests, Store Settings, notifications, the
  Staff Directory and Roles & Permissions stay Administrator-only.
- Permissions are read from the database once per request.
"""

from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .models import RolePermission, User

Permission = RolePermission.Permission

# What each permission opens, shown on the Roles & Permissions page.
DESCRIPTIONS = {
    Permission.PRODUCTS_VIEW: "Product list and details.",
    Permission.INVENTORY_MANAGE: (
        "Add and edit products, receive stock, upload images; manage categories, "
        "brands, manufacturers and suppliers. Includes View products."
    ),
    Permission.INCOMING_STOCK_VIEW: (
        "Incoming Stock log, batch details and batch labels (up to one label per unit received, "
        "at the price fixed on the batch)."
    ),
    Permission.LABELS_REPRINT: (
        "Reprint labels for a batch (damaged stickers) or relabel its remaining stock at the "
        "current price, with a reason. Every reprint is logged. Includes Incoming stock."
    ),
    Permission.COST_MONITOR_VIEW: "Cost Monitor: cost changes and low-margin products.",
    Permission.ACTIVITY_LOG_VIEW: "Inventory Activity Logs: who did what, and when.",
    Permission.POS_SELL: "Point of Sale: sell products, take payment, print receipts. Includes their own sales history.",
    Permission.SALES_VIEW: "Sales history of every cashier, with totals and gross profit.",
    Permission.POS_DISCOUNT: (
        "Discount button at the POS: percent or peso amount with a reason, up to the "
        "Max manual discount % in Store Settings (Administrators have no cap)."
    ),
    Permission.POS_RETURNS: (
        "Returns & Exchanges: void a sale on the same day (before the drawer is closed), take back items "
        "(back to stock or damaged) and refund them, or exchange them for other items. A reason is required; "
        "stock and the books are updated automatically."
    ),
    Permission.CUSTOMERS_MANAGE: "Customers page: register and edit customers (name, phone, email, address).",
    Permission.CUSTOMERS_VIP: "Make a customer VIP and set their automatic discount %. Includes Register customers.",
    Permission.CUSTOMERS_CREDIT: (
        "Give a customer store credit: approve or reject credit limit requests, and set or change a "
        "customer's credit limit on the Credit Requests page. Needs an ID on file."
    ),
    Permission.CREDIT_REQUEST: (
        "Ask for a credit limit for a customer (with a reason) from the customer's page; the Owner or "
        "Accounting approves it. Includes Register customers."
    ),
    Permission.CREDIT_PAYMENTS: "Record payments a customer makes toward their store-credit balance.",
    Permission.FIN_REPORTS_VIEW: (
        "Accounting reports (Trial Balance, Income Statement, Balance Sheet, ledgers, aging) and the "
        "journal, expenses, payables and cash closings, read-only."
    ),
    Permission.EXPENSES_RECORD: "Record and void store expenses (rent, utilities, supplies, ...).",
    Permission.PAYABLES_MANAGE: "Supplier bills and payments to suppliers.",
    Permission.CASH_CLOSING_OWN: "Count and close their own cash drawer at the end of the day.",
    Permission.CASH_CLOSING_ALL: "Close any cashier's drawer and see every cash closing. Includes own drawer.",
    Permission.JOURNAL_MANUAL: (
        "Manual journal entries, opening balances, owner capital and drawings, and transfers between "
        "cash and bank. Includes View financial reports."
    ),
    Permission.ACCOUNTING_SETUP: (
        "Chart of accounts, account mapping and VAT settings, and closing accounting periods. "
        "Only Administrators can reopen a closed period."
    ),
}

# Managing inventory needs the product pages (create/edit lead to them).
IMPLIED = {
    Permission.INVENTORY_MANAGE: {Permission.PRODUCTS_VIEW},
    Permission.LABELS_REPRINT: {Permission.INCOMING_STOCK_VIEW},
    Permission.CUSTOMERS_VIP: {Permission.CUSTOMERS_MANAGE},
    Permission.CREDIT_REQUEST: {Permission.CUSTOMERS_MANAGE},
    Permission.CASH_CLOSING_ALL: {Permission.CASH_CLOSING_OWN},
    Permission.JOURNAL_MANUAL: {Permission.FIN_REPORTS_VIEW},
}

# Roles whose permissions can be adjusted (everything except Administrator).
EDITABLE_ROLES = [value for value, _ in User.Roles.choices if value != User.Roles.ADMIN]

# Initial permissions; identical to the fixed access before this page existed.
DEFAULTS = {
    Permission.PRODUCTS_VIEW: {User.Roles.OWNER, User.Roles.CEO, User.Roles.INVENTORY, User.Roles.ACCOUNTING},
    Permission.INVENTORY_MANAGE: {User.Roles.INVENTORY},
    Permission.INCOMING_STOCK_VIEW: {User.Roles.OWNER, User.Roles.CEO, User.Roles.INVENTORY},
    Permission.COST_MONITOR_VIEW: {User.Roles.OWNER, User.Roles.CEO},
    Permission.LABELS_REPRINT: {User.Roles.OWNER},
    Permission.ACTIVITY_LOG_VIEW: {User.Roles.OWNER, User.Roles.CEO},
    Permission.POS_SELL: {User.Roles.CASHIER},
    Permission.SALES_VIEW: {User.Roles.OWNER, User.Roles.CEO, User.Roles.ACCOUNTING},
    Permission.POS_DISCOUNT: {User.Roles.CASHIER},
    Permission.POS_RETURNS: {User.Roles.CASHIER},
    Permission.CUSTOMERS_MANAGE: {User.Roles.CASHIER},
    Permission.CUSTOMERS_VIP: set(),  # Administrator only until granted
    Permission.CUSTOMERS_CREDIT: {User.Roles.OWNER, User.Roles.ACCOUNTING},
    Permission.CREDIT_REQUEST: {User.Roles.CASHIER},
    Permission.CREDIT_PAYMENTS: {User.Roles.CASHIER, User.Roles.ACCOUNTING},
    Permission.FIN_REPORTS_VIEW: {User.Roles.OWNER, User.Roles.CEO, User.Roles.ACCOUNTING},
    Permission.EXPENSES_RECORD: {User.Roles.ACCOUNTING},
    Permission.PAYABLES_MANAGE: {User.Roles.ACCOUNTING},
    Permission.CASH_CLOSING_OWN: {User.Roles.CASHIER, User.Roles.ACCOUNTING},
    Permission.CASH_CLOSING_ALL: {User.Roles.ACCOUNTING},
    Permission.JOURNAL_MANUAL: {User.Roles.ACCOUNTING},
    Permission.ACCOUNTING_SETUP: set(),  # Administrator only until granted
}


def has_full_access(user):
    return user.is_authenticated and (user.is_superuser or user.role == User.Roles.ADMIN)


def role_permission_map():
    """{permission: set(roles)} from the database."""
    granted = {perm: set() for perm in Permission.values}
    for role, perm in RolePermission.objects.values_list("role", "permission"):
        granted.setdefault(perm, set()).add(role)
    return granted


def _cached_map(request):
    if request is None:
        return role_permission_map()
    if not hasattr(request, "_role_permission_map"):
        request._role_permission_map = role_permission_map()
    return request._role_permission_map


def user_can(user, permission, request=None):
    if not user.is_authenticated:
        return False
    if has_full_access(user):
        return True
    return user.role in _cached_map(request).get(permission, set())


def permissions_for(user, request=None):
    """{permission_key: bool} for templates (`can.products_view` etc.)."""
    return {perm: user_can(user, perm, request) for perm in Permission.values}


def permission_required(permission):
    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def _wrapped_view(request, *args, **kwargs):
            if user_can(request.user, permission, request):
                return view_func(request, *args, **kwargs)
            messages.error(request, "You do not have permission to access this page.")
            raise PermissionDenied

        return _wrapped_view

    return decorator


def any_permission_required(*permissions):
    """Allow the view when the user has at least one of the permissions."""

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def _wrapped_view(request, *args, **kwargs):
            if any(user_can(request.user, p, request) for p in permissions):
                return view_func(request, *args, **kwargs)
            messages.error(request, "You do not have permission to access this page.")
            raise PermissionDenied

        return _wrapped_view

    return decorator


def with_implied(granted):
    """Add implied permissions to a set of (role, permission) pairs."""
    result = set(granted)
    for role, perm in granted:
        for implied in IMPLIED.get(perm, ()):
            result.add((role, implied))
    return result
