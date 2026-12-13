from django.db import migrations

# Default access for the new Sales permissions. Literal values on purpose.
DEFAULTS = {
    "pos_sell": ["CASHIER"],
    "sales_view": ["OWNER", "CEO", "ACCOUNTING"],
}


def seed(apps, schema_editor):
    RolePermission = apps.get_model("accounts", "RolePermission")
    for permission, roles in DEFAULTS.items():
        for role in roles:
            RolePermission.objects.get_or_create(role=role, permission=permission)


def unseed(apps, schema_editor):
    apps.get_model("accounts", "RolePermission").objects.filter(permission__in=DEFAULTS).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0008_pos_permissions"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
