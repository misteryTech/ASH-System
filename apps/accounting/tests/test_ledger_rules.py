"""Double-entry rules: balance, immutability, reversal, periods, uniqueness."""

from django.test import TestCase

from apps.accounting import services
from apps.accounting.models import AccountingError, JournalEntry, JournalLine, PeriodReopenLog
from apps.accounts.models import User

from .helpers import D, acct, last_month_day, lines, make_user, today


class BalanceTests(TestCase):
    def setUp(self):
        self.user = make_user(User.Roles.ACCOUNTING)

    def test_unbalanced_entry_cannot_be_posted(self):
        with self.assertRaisesMessage(AccountingError, "does not balance"):
            services.create_entry(date=today(), description="x", user=self.user,
                                  lines=[(acct("1010"), "100", 0, ""), (acct("3010"), 0, "90", "")])
        self.assertFalse(JournalEntry.objects.exists())

    def test_zero_entry_cannot_be_posted(self):
        with self.assertRaisesMessage(AccountingError, "no amounts"):
            services.create_entry(date=today(), description="x", user=self.user,
                                  lines=[(acct("1010"), "0", 0, ""), (acct("3010"), 0, "0", "")])

    def test_line_with_both_sides_is_refused(self):
        with self.assertRaisesMessage(AccountingError, "both a debit and a credit"):
            services.create_entry(date=today(), description="x", user=self.user,
                                  lines=[(acct("1010"), "100", "100", "")])

    def test_unbalanced_draft_can_be_saved_but_not_posted(self):
        draft = services.create_entry(date=today(), description="WIP", user=self.user, post=False,
                                      lines=[(acct("1010"), "100", 0, "")])
        self.assertEqual(draft.status, JournalEntry.Status.DRAFT)
        with self.assertRaisesMessage(AccountingError, "does not balance"):
            services.post_entry(draft, self.user)
        services.replace_draft(draft, date=today(), description="Done",
                               lines=[(acct("1010"), "100", 0, ""), (acct("3010"), 0, "100", "")])
        services.post_entry(draft, self.user)
        draft.refresh_from_db()
        self.assertEqual(draft.status, JournalEntry.Status.POSTED)
        self.assertRegex(draft.entry_number, rf"^JE-{today():%Y%m%d}-\d{{4}}$")

    def test_inactive_account_cannot_be_posted_to(self):
        account = acct("6090")
        account.is_active = False
        account.save()
        with self.assertRaisesMessage(AccountingError, "inactive"):
            services.create_entry(date=today(), description="x", user=self.user,
                                  lines=[(account, "10", 0, ""), (acct("1010"), 0, "10", "")])


class PostedEntryTests(TestCase):
    def setUp(self):
        self.user = make_user(User.Roles.ACCOUNTING)
        self.entry = services.create_entry(date=today(), description="Capital", user=self.user,
                                           lines=[(acct("1010"), "1000", 0, ""), (acct("3010"), 0, "1000", "")])

    def test_posted_entry_cannot_be_edited(self):
        self.entry.description = "Changed"
        with self.assertRaises(AccountingError):
            self.entry.save()
        with self.assertRaises(AccountingError):
            services.replace_draft(self.entry, date=today(), description="x", lines=[])

    def test_posted_entry_cannot_be_deleted(self):
        with self.assertRaises(AccountingError):
            self.entry.delete()
        self.assertTrue(JournalEntry.objects.filter(pk=self.entry.pk).exists())

    def test_posted_lines_cannot_be_changed_or_deleted(self):
        line = self.entry.lines.first()
        line.debit = D("5")
        with self.assertRaises(AccountingError):
            line.save()
        with self.assertRaises(AccountingError):
            line.delete()
        with self.assertRaises(AccountingError):
            JournalLine(entry=self.entry, account=acct("1010"), debit=D("1")).save()

    def test_reversal_swaps_lines_and_links_back(self):
        reversal = services.reverse_entry(self.entry, self.user, reason="Wrong account")
        self.entry.refresh_from_db()
        self.assertEqual(self.entry.status, JournalEntry.Status.REVERSED)
        self.assertEqual(reversal.reversal_of, self.entry)
        self.assertEqual(reversal.source_type, JournalEntry.SourceType.REVERSAL)
        self.assertEqual(lines(reversal), {"1010": (0, D("1000.00")), "3010": (D("1000.00"), 0)})
        self.assertIn("Wrong account", reversal.description)
        self.assertEqual(services.balance_of(acct("1010")), 0)
        with self.assertRaisesMessage(AccountingError, "Only a posted entry"):
            services.reverse_entry(self.entry, self.user)

    def test_reversal_page_refuses_automatic_entries(self):
        from django.urls import reverse

        from .helpers import stocked

        stocked(qty=1)
        auto = JournalEntry.objects.get(source_type="STOCK_RECEIPT")
        self.client.force_login(self.user)
        self.client.post(reverse("accounting:journal_reverse", args=[auto.pk]), {"reason": "x"})
        auto.refresh_from_db()
        self.assertEqual(auto.status, JournalEntry.Status.POSTED)

    def test_source_cannot_be_posted_twice(self):
        kwargs = dict(date=today(), description="x", user=self.user, source_type="SALE", source_id=999,
                      lines=[(acct("1010"), "1", 0, ""), (acct("4010"), 0, "1", "")])
        services.create_entry(**kwargs)
        with self.assertRaisesMessage(AccountingError, "already in the books"):
            services.create_entry(**kwargs)
        self.assertEqual(JournalEntry.objects.filter(source_type="SALE", source_id=999).count(), 1)


class PeriodTests(TestCase):
    def setUp(self):
        self.admin = make_user(User.Roles.ADMIN)
        self.accountant = make_user(User.Roles.ACCOUNTING)
        self.period = services.period_for(last_month_day())

    def post_last_month(self):
        return services.create_entry(date=last_month_day(), description="Late", user=self.accountant,
                                     lines=[(acct("6090"), "50", 0, ""), (acct("1010"), 0, "50", "")])

    def test_closed_period_blocks_posting_and_reversal_into_it(self):
        entry = self.post_last_month()
        services.close_period(self.period, self.admin)
        with self.assertRaisesMessage(AccountingError, "is closed"):
            self.post_last_month()
        with self.assertRaisesMessage(AccountingError, "is closed"):
            services.reverse_entry(entry, self.admin, date=last_month_day())
        # Correcting it today (an open period) is fine.
        services.reverse_entry(entry, self.admin, date=today())

    def test_current_month_cannot_be_closed_early(self):
        with self.assertRaisesMessage(AccountingError, "has not ended"):
            services.close_period(services.period_for(today()), self.admin)

    def test_period_with_drafts_cannot_be_closed(self):
        services.create_entry(date=last_month_day(), description="WIP", user=self.accountant, post=False,
                              lines=[(acct("1010"), "1", 0, "")])
        with self.assertRaisesMessage(AccountingError, "draft"):
            services.close_period(self.period, self.admin)

    def test_only_admin_reopens_and_reason_is_logged(self):
        from django.urls import reverse

        services.close_period(self.period, self.admin)
        url = reverse("accounting:period_reopen", args=[self.period.pk])
        self.client.force_login(self.accountant)
        self.assertEqual(self.client.post(url, {"reason": "fix"}).status_code, 403)
        self.client.force_login(self.admin)
        self.client.post(url, {"reason": ""})
        self.period.refresh_from_db()
        self.assertTrue(self.period.is_closed)  # reason required
        self.client.post(url, {"reason": "Supplier invoice arrived late"})
        self.period.refresh_from_db()
        self.assertFalse(self.period.is_closed)
        log = PeriodReopenLog.objects.get()
        self.assertEqual((log.reason, log.reopened_by), ("Supplier invoice arrived late", self.admin))
        self.post_last_month()  # allowed again
