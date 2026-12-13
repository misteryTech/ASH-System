from django.db import migrations

# "accounting_setup" has no default role: only Administrators until granted.
DEFAULTS = {
    "fin_reports_view": ["OWNER", "CEO", "ACCOUNTING"],
    "expenses_record": ["ACCOUNTING"],
    "payables_manage": ["ACCOUNTING"],
    "cash_closing_own": ["CASHIER", "ACCOUNTING"],
    "cash_closing_all": ["ACCOUNTING"],
    "journal_manual": ["ACCOUNTING"],
}


def seed(apps, schema_editor):
    RolePermission = apps.get_model("accounts", "RolePermission")
    for permission, roles in DEFAULTS.items():
        for role in roles:
            RolePermission.objects.get_or_create(role=role, permission=permission)


def unseed(apps, schema_editor):
    apps.get_model("accounts", "RolePermission").objects.filter(
        permission__in=list(DEFAULTS) + ["accounting_setup"]
    ).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0014_accounting_permissions"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
