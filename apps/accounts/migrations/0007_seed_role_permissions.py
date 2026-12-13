from django.db import migrations

# Same access every role had before permissions became adjustable.
# Literal values on purpose: migrations must not depend on current code.
DEFAULTS = {
    "products_view": ["OWNER", "CEO", "INVENTORY", "ACCOUNTING"],
    "inventory_manage": ["INVENTORY"],
    "incoming_stock_view": ["OWNER", "CEO", "INVENTORY"],
    "cost_monitor_view": ["OWNER", "CEO"],
    "activity_log_view": ["OWNER", "CEO"],
}


def seed(apps, schema_editor):
    RolePermission = apps.get_model("accounts", "RolePermission")
    for permission, roles in DEFAULTS.items():
        for role in roles:
            RolePermission.objects.get_or_create(role=role, permission=permission)


def unseed(apps, schema_editor):
    apps.get_model("accounts", "RolePermission").objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0006_role_permissions"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
