"""Inventory page access. Which roles hold each permission is set by the
Administrator on Administration → Roles & Permissions (see
apps/accounts/permissions.py); Administrators always have access."""

from apps.accounts.permissions import Permission, permission_required

inventory_view_required = permission_required(Permission.PRODUCTS_VIEW)
inventory_manage_required = permission_required(Permission.INVENTORY_MANAGE)
incoming_stock_view_required = permission_required(Permission.INCOMING_STOCK_VIEW)
cost_monitor_view_required = permission_required(Permission.COST_MONITOR_VIEW)
inventory_log_view_required = permission_required(Permission.ACTIVITY_LOG_VIEW)
