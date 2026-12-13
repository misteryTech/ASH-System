from datetime import date, datetime, timezone as dt_timezone

from django.db.models.functions import Coalesce
from django.test import TestCase, override_settings

from apps.inventory.models import InventoryActivityLog
from apps.inventory.views import _local_created_date


@override_settings(TIME_ZONE="Asia/Manila")
class LocalCreatedDateTests(TestCase):
    """created_at must be bucketed by the store's local date, not UTC's,
    and without relying on MySQL time-zone tables."""

    def _log(self, created_utc, activity_date=None):
        log = InventoryActivityLog.objects.create(
            action=InventoryActivityLog.Action.STOCK_ADDED, activity_date=activity_date
        )
        InventoryActivityLog.objects.filter(pk=log.pk).update(created_at=created_utc)
        return log

    def _effective(self, log):
        return (
            InventoryActivityLog.objects.filter(pk=log.pk)
            .annotate(effective_date=Coalesce("activity_date", _local_created_date()))
            .values_list("effective_date", flat=True)
            .get()
        )

    def test_early_morning_counts_as_local_day(self):
        # 17:30 UTC on Jan 1 is 01:30 on Jan 2 in Manila.
        log = self._log(datetime(2026, 1, 1, 17, 30, tzinfo=dt_timezone.utc))
        self.assertEqual(self._effective(log), date(2026, 1, 2))

    def test_late_evening_stays_on_same_day(self):
        # 15:59 UTC is 23:59 in Manila, still the same calendar day.
        log = self._log(datetime(2026, 1, 1, 15, 59, tzinfo=dt_timezone.utc))
        self.assertEqual(self._effective(log), date(2026, 1, 1))

    def test_activity_date_wins(self):
        log = self._log(datetime(2026, 1, 1, 17, 30, tzinfo=dt_timezone.utc), activity_date=date(2025, 12, 30))
        self.assertEqual(self._effective(log), date(2025, 12, 30))

    def test_date_range_filter(self):
        log = self._log(datetime(2026, 1, 31, 18, 0, tzinfo=dt_timezone.utc))  # Feb 1, 02:00 Manila
        qs = InventoryActivityLog.objects.annotate(
            effective_date=Coalesce("activity_date", _local_created_date())
        )
        self.assertFalse(qs.filter(pk=log.pk, effective_date__lte=date(2026, 1, 31)).exists())
        self.assertTrue(qs.filter(pk=log.pk, effective_date__gte=date(2026, 2, 1)).exists())
