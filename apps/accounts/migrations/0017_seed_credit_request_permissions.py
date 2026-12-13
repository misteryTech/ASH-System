from django.db import migrations

# Credit limits are now set only by the Owner and Accounting (Administrators
# always can); Cashiers request them.
APPROVERS = ["OWNER", "ACCOUNTING"]


def seed(apps, schema_editor):
    RolePermission = apps.get_model("accounts", "RolePermission")
    RolePermission.objects.filter(permission="customers_credit").exclude(role__in=APPROVERS).delete()
    for role in APPROVERS:
        RolePermission.objects.get_or_create(role=role, permission="customers_credit")
    RolePermission.objects.get_or_create(role="CASHIER", permission="credit_request")


def unseed(apps, schema_editor):
    RolePermission = apps.get_model("accounts", "RolePermission")
    RolePermission.objects.filter(permission="credit_request").delete()
    RolePermission.objects.filter(permission="customers_credit", role__in=APPROVERS).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0016_credit_request_permission"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
