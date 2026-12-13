from django.db import migrations

# "customers_credit" has no default role: only Administrators until granted.
DEFAULTS = {
    "credit_payments": ["CASHIER", "ACCOUNTING"],
}


def seed(apps, schema_editor):
    RolePermission = apps.get_model("accounts", "RolePermission")
    for permission, roles in DEFAULTS.items():
        for role in roles:
            RolePermission.objects.get_or_create(role=role, permission=permission)


def unseed(apps, schema_editor):
    apps.get_model("accounts", "RolePermission").objects.filter(
        permission__in=list(DEFAULTS) + ["customers_credit"]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0012_credit_permissions"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
