from django.db import migrations

# The counter payment methods the POS takes (store credit is for registered customers only).
DEFAULTS = [("Cash", 0), ("GCash / Maya", 1), ("Card", 2)]


def seed(apps, schema_editor):
    Option = apps.get_model("store", "ShopPaymentOption")
    if not Option.objects.exists():
        Option.objects.bulk_create([Option(name=name, sort_order=order) for name, order in DEFAULTS])


def unseed(apps, schema_editor):
    apps.get_model("store", "ShopPaymentOption").objects.filter(name__in=[n for n, _ in DEFAULTS], logo="").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("store", "0005_shop_payment_option"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
