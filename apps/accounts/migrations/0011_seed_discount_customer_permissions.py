from django.db import migrations

# Defaults for the discount / customer permissions. Literal values on purpose.
# "customers_vip" has no default role: only Administrators until granted.
DEFAULTS = {
    "pos_discount": ["CASHIER"],
    "customers_manage": ["CASHIER"],
}


def seed(apps, schema_editor):
    RolePermission = apps.get_model("accounts", "RolePermission")
    for permission, roles in DEFAULTS.items():
        for role in roles:
            RolePermission.objects.get_or_create(role=role, permission=permission)


def unseed(apps, schema_editor):
    apps.get_model("accounts", "RolePermission").objects.filter(
        permission__in=list(DEFAULTS) + ["customers_vip"]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0010_discount_customer_permissions"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
