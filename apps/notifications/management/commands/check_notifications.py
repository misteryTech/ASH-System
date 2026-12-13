from django.core.management.base import BaseCommand

from apps.notifications.models import Notification
from apps.notifications.services import check_accounting_alerts, check_expiring_batches


class Command(BaseCommand):
    help = (
        "Send expiring/expired stock alerts and accounting alerts (bills due or overdue, store credit "
        "overdue, cash over/short, unclosed month) to Administrators and Owners. Safe to run repeatedly, e.g. daily."
    )

    def handle(self, *args, **options):
        before = Notification.objects.count()
        check_expiring_batches()
        check_accounting_alerts()
        self.stdout.write(self.style.SUCCESS(f"Created {Notification.objects.count() - before} notification(s)."))
