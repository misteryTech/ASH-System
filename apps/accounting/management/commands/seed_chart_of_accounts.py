from django.core.management.base import BaseCommand

from apps.accounting.chart import seed_chart
from apps.accounting.models import Account, AccountingSettings


class Command(BaseCommand):
    help = "Add the default chart of accounts and account mapping (safe to run again: only adds what is missing)."

    def handle(self, *args, **options):
        created, settings_created = seed_chart(Account, AccountingSettings)
        self.stdout.write(
            self.style.SUCCESS(
                f"{created} account(s) added, {Account.objects.count()} in the chart. "
                + ("Account mapping created." if settings_created else "Account mapping already set; left unchanged.")
            )
        )
