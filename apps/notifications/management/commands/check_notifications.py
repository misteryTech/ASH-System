from django.core.management.base import BaseCommand

from apps.notifications.models import Notification
from apps.notifications.services import check_expiring_batches


class Command(BaseCommand):
    help = "Send expiring/expired stock batch alerts to Administrators (safe to run repeatedly, e.g. daily)."

    def handle(self, *args, **options):
        before = Notification.objects.count()
        check_expiring_batches()
        self.stdout.write(self.style.SUCCESS(f"Created {Notification.objects.count() - before} notification(s)."))
