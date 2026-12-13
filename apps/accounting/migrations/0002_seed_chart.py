from django.db import migrations

from apps.accounting.chart import seed_chart


def seed(apps, schema_editor):
    seed_chart(apps.get_model("accounting", "Account"), apps.get_model("accounting", "AccountingSettings"))


class Migration(migrations.Migration):

    dependencies = [
        ("accounting", "0001_initial"),
    ]

    operations = [
        # Reverse leaves the accounts: deleting them would lose journal lines.
        migrations.RunPython(seed, migrations.RunPython.noop),
    ]
