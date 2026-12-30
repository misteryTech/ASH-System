import datetime
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounting.models import JournalEntry
from apps.accounting.reports import receivable_items
from apps.accounting.services import account_balances, close_cash_drawer, drawer_summary
from apps.accounts.models import User
from apps.inventory.models import BatchConsumption, InventoryActivityLog
from apps.inventory.tests.helpers import make_user

from . import returns
from .models import Customer, Sale, SaleReturn
from .services import create_sale
from .tests import next_ref, stocked_product


def balances():
    """{account code: debit − credit} from the posted books."""
    from apps.accounting.models import Account

    codes = dict(Account.objects.values_list("pk", "code"))
    return {codes[pk]: d - c for pk, (d, c) in account_balances().items()}


def moved(before):
    """What changed in the books since the snapshot (stock purchases in the
    test setup also move cash, so tests compare before and after)."""
    after = balances()
    return {code: after.get(code, Decimal("0")) - before.get(code, Decimal("0")) for code in set(after) | set(before)}


class VoidTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.product = stocked_product(qty=10, cost="40.00", price="100.00")
        self.before_sale = balances()
        self.sale = create_sale(
            cashier=self.cashier, lines=[(self.product.pk, 3)], payment_method="CASH", amount_tendered=Decimal("300")
        )

    def test_void_puts_everything_back_and_reverses_the_books(self):
        ret = returns.void_sale(self.sale, user=self.cashier, reason="wrong item rung up")
        self.sale.refresh_from_db()
        self.product.refresh_from_db()
        self.assertTrue(self.sale.is_voided)
        self.assertEqual(self.product.quantity_on_hand, 10)
        self.assertEqual((ret.kind, ret.refund_amount, ret.refund_method), ("VOID", Decimal("300.00"), "CASH"))
        self.assertTrue(ret.number.startswith("VD-"))
        sale_entry = JournalEntry.objects.get(source_type="SALE", source_id=self.sale.pk)
        self.assertEqual(sale_entry.status, JournalEntry.Status.REVERSED)
        self.assertTrue(JournalEntry.objects.filter(reversal_of=sale_entry).exists())
        b = moved(self.before_sale)
        for code in ("1010", "4010", "5010", "1200"):  # cash, revenue and COGS back to zero
            self.assertEqual(b.get(code, Decimal("0")), Decimal("0"), code)
        self.assertEqual(drawer_summary(self.cashier, timezone.localdate())["expected_cash"], Decimal("0.00"))
        self.assertTrue(InventoryActivityLog.objects.filter(action="CUSTOMER_RETURN").exists())

    def test_void_works_for_a_product_in_the_trash(self):
        from apps.inventory.trash import move_to_trash

        move_to_trash([self.product], self.cashier)
        returns.void_sale(self.sale, user=self.cashier, reason="wrong item rung up")
        self.product.refresh_from_db()
        self.assertEqual((self.product.quantity_on_hand, self.product.is_active), (10, False))

    def test_void_rules(self):
        with self.assertRaisesMessage(returns.ReturnError, "Give a reason"):
            returns.void_sale(self.sale, user=self.cashier, reason="")
        returns.void_sale(self.sale, user=self.cashier, reason="mistake")
        with self.assertRaisesMessage(returns.ReturnError, "already voided"):
            returns.void_sale(self.sale, user=self.cashier, reason="again")

    def test_void_only_on_the_same_day(self):
        tomorrow = timezone.localdate() + datetime.timedelta(days=1)
        self.assertIn("only be voided on the day", returns.void_block_reason(self.sale, today=tomorrow))

    def test_no_void_after_a_return_or_after_the_drawer_closed(self):
        returns.process_return(
            self.sale, returns=[(self.sale.items.get().pk, 1, True)], reason="too many", user=self.cashier
        )
        self.assertIn("already returned", returns.void_block_reason(self.sale))
        other = create_sale(cashier=self.cashier, lines=[(self.product.pk, 1)], payment_method="CASH", amount_tendered=Decimal("100"))
        close_cash_drawer(cashier=self.cashier, date=timezone.localdate(), counts={"b1000": 1}, user=self.cashier)
        self.assertIn("drawer for today is already closed", returns.void_block_reason(other))

    def test_voided_sales_drop_out_of_sales_totals(self):
        returns.void_sale(self.sale, user=self.cashier, reason="mistake")
        self.client.force_login(self.cashier)
        resp = self.client.get(reverse("sales:sale_list"))
        self.assertEqual(resp.context["stats"]["count"], 0)
        self.assertEqual(resp.context["stats"]["voided"], 1)
        self.assertContains(resp, "VOID")

    def test_void_on_credit_lowers_the_balance(self):
        customer = Customer.objects.create(name="Juan", id_type="DRIVERS", id_number="X1", credit_limit=Decimal("1000"))
        sale = create_sale(cashier=self.cashier, lines=[(self.product.pk, 2)], payment_method="CREDIT", customer_id=customer.pk)
        customer.refresh_from_db()
        self.assertEqual(customer.credit_balance, Decimal("200.00"))
        returns.void_sale(sale, user=self.cashier, reason="customer cancelled")
        customer.refresh_from_db()
        self.assertEqual(customer.credit_balance, Decimal("0.00"))
        self.assertEqual(receivable_items(timezone.localdate()), [])


class ReturnTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.product = stocked_product(qty=10, cost="40.00", price="100.00")
        self.sale = create_sale(
            cashier=self.cashier, lines=[(self.product.pk, 4)], payment_method="CASH", amount_tendered=Decimal("400")
        )
        self.item = self.sale.items.get()

    def test_partial_return_back_to_stock(self):
        before = balances()
        ret = returns.process_return(self.sale, returns=[(self.item.pk, 1, True)], reason="wrong size", user=self.cashier)
        self.product.refresh_from_db()
        self.item.refresh_from_db()
        self.assertEqual(self.product.quantity_on_hand, 7)
        self.assertEqual((self.item.quantity_returned, self.item.amount_returned), (1, Decimal("100.00")))
        self.assertEqual((ret.kind, ret.refund_amount, ret.refund_method), ("RETURN", Decimal("100.00"), "CASH"))
        self.assertEqual(ret.cost_restocked, Decimal("40.00"))
        b = moved(before)
        self.assertEqual(b["1010"], Decimal("-100.00"))     # cash back to the customer
        self.assertEqual(b["4040"], Decimal("100.00"))      # Sales Returns (contra-revenue)
        self.assertEqual(b["5010"], Decimal("-40.00"))      # COGS of the returned unit undone
        self.assertEqual(b["1200"], Decimal("40.00"))       # back in inventory
        self.assertEqual(drawer_summary(self.cashier, timezone.localdate())["expected_cash"], Decimal("300.00"))
        self.assertEqual(sum(r.quantity_returned for r in BatchConsumption.objects.all()), 1)

    def test_damaged_return_goes_to_inventory_loss(self):
        before = balances()
        ret = returns.process_return(self.sale, returns=[(self.item.pk, 2, False)], reason="broken", user=self.cashier)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity_on_hand, 6)  # not put back
        self.assertEqual(ret.cost_damaged, Decimal("80.00"))
        b = moved(before)
        self.assertEqual(b["5020"], Decimal("80.00"))       # Inventory Loss
        self.assertEqual(b["5010"], Decimal("-80.00"))      # moved out of COGS
        self.assertEqual(b.get("1200", Decimal("0")), Decimal("0"))  # not back in inventory

    def test_cannot_return_more_than_sold(self):
        returns.process_return(self.sale, returns=[(self.item.pk, 3, True)], reason="x return", user=self.cashier)
        with self.assertRaisesMessage(returns.ReturnError, "Only 1 of"):
            returns.process_return(self.sale, returns=[(self.item.pk, 2, True)], reason="again", user=self.cashier)
        with self.assertRaisesMessage(returns.ReturnError, "Enter how many"):
            returns.process_return(self.sale, returns=[(self.item.pk, 0, True)], reason="nothing", user=self.cashier)

    def test_discount_is_shared_and_cents_add_up(self):
        sale = create_sale(
            cashier=self.cashier, lines=[(self.product.pk, 3)], payment_method="CASH", amount_tendered=Decimal("300"),
            manual_discount={"type": "AMOUNT", "value": "10", "reason": "loyal"},
        )
        item = sale.items.get()
        first = returns.process_return(sale, returns=[(item.pk, 1, True)], reason="one back", user=self.cashier)
        rest = returns.process_return(sale, returns=[(item.pk, 2, True)], reason="rest back", user=self.cashier)
        self.assertEqual(first.refund_amount, Decimal("96.67"))
        self.assertEqual(first.refund_amount + rest.refund_amount, Decimal("290.00"))

    def test_credit_refund_lowers_what_the_customer_owes(self):
        customer = Customer.objects.create(name="Maria", id_type="PHILSYS", id_number="Y2", credit_limit=Decimal("1000"))
        sale = create_sale(cashier=self.cashier, lines=[(self.product.pk, 2)], payment_method="CREDIT", customer_id=customer.pk)
        returns.process_return(sale, returns=[(sale.items.get().pk, 1, True)], reason="one too many", user=self.cashier)
        customer.refresh_from_db()
        self.assertEqual(customer.credit_balance, Decimal("100.00"))
        self.assertEqual(receivable_items(timezone.localdate())[0]["balance"], Decimal("100.00"))
        self.assertEqual(balances()["1100"], Decimal("100.00"))  # receivable: 200 charged − 100 back


class ExchangeTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.shirt = stocked_product(qty=5, cost="40.00", price="100.00")
        self.jacket = stocked_product(qty=5, cost="90.00", price="250.00")
        self.cap = stocked_product(qty=5, cost="20.00", price="60.00")
        self.sale = create_sale(
            cashier=self.cashier, lines=[(self.shirt.pk, 2)], payment_method="CASH", amount_tendered=Decimal("200")
        )
        self.item = self.sale.items.get()

    def test_dearer_exchange_customer_pays_the_difference(self):
        before = balances()
        ret = returns.process_return(
            self.sale, returns=[(self.item.pk, 1, True)], replacements=[(self.jacket.pk, 1)], reason="wanted a jacket",
            collected_method="CASH", amount_tendered=Decimal("200"), user=self.cashier,
        )
        self.assertEqual((ret.kind, ret.collected_amount, ret.change_due), ("EXCHANGE", Decimal("150.00"), Decimal("50.00")))
        self.jacket.refresh_from_db()
        self.shirt.refresh_from_db()
        self.assertEqual((self.shirt.quantity_on_hand, self.jacket.quantity_on_hand), (4, 4))
        b = moved(before)
        self.assertEqual(b["1010"], Decimal("150.00"))     # difference paid in cash
        self.assertEqual(b["4010"], Decimal("-250.00"))    # jacket sold
        self.assertEqual(b["4040"], Decimal("100.00"))     # shirt returned
        self.assertEqual(b["5010"], Decimal("50.00"))      # −40 shirt + 90 jacket
        self.assertEqual(b["1200"], Decimal("-50.00"))
        self.assertEqual(sum(b.values()), Decimal("0"))
        self.assertEqual(drawer_summary(self.cashier, timezone.localdate())["expected_cash"], Decimal("350.00"))

    def test_cheaper_exchange_refunds_the_difference(self):
        ret = returns.process_return(
            self.sale, returns=[(self.item.pk, 1, True)], replacements=[(self.cap.pk, 1)], reason="prefers a cap",
            user=self.cashier,
        )
        self.assertEqual((ret.refund_amount, ret.refund_method), (Decimal("40.00"), "CASH"))

    def test_card_payment_for_the_difference_needs_a_reference(self):
        with self.assertRaisesMessage(returns.ReturnError, "card transaction"):
            returns.process_return(
                self.sale, returns=[(self.item.pk, 1, True)], replacements=[(self.jacket.pk, 1)], reason="jacket",
                collected_method="CARD", user=self.cashier,
            )
        self.assertFalse(SaleReturn.objects.exists())
        self.jacket.refresh_from_db()
        self.assertEqual(self.jacket.quantity_on_hand, 5)  # nothing changed

    def test_vat_is_split_when_registered(self):
        from apps.accounting.models import AccountingSettings

        s = AccountingSettings.load()
        s.vat_registered = True
        s.save()
        before = balances()
        returns.process_return(
            self.sale, returns=[(self.item.pk, 1, True)], replacements=[(self.jacket.pk, 1)], reason="jacket",
            collected_method="E_WALLET", payment_reference=next_ref(), user=self.cashier,
        )
        b = moved(before)
        self.assertEqual(sum(b.values()), Decimal("0"))
        self.assertEqual(b["1030"], Decimal("150.00"))     # e-wallet clearing
        self.assertEqual(b["2100"], Decimal("-16.08"))     # output VAT: 26.79 on the jacket − 10.71 on the shirt


class ReturnPagesTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.product = stocked_product(qty=5, cost="40.00", price="100.00")
        self.other = stocked_product(qty=5, cost="50.00", price="120.00")
        self.sale = create_sale(
            cashier=self.cashier, lines=[(self.product.pk, 2)], payment_method="CASH", amount_tendered=Decimal("200")
        )
        self.client.force_login(self.cashier)

    def test_find_by_receipt_number(self):
        resp = self.client.get(reverse("sales:return_list"), {"receipt": self.sale.receipt_number.lower()})
        self.assertRedirects(resp, reverse("sales:return_create", args=[self.sale.pk]))
        resp = self.client.get(reverse("sales:return_list"), {"receipt": "OR-NOPE"})
        self.assertContains(resp, "No sale with receipt number")

    def test_exchange_through_the_page(self):
        item = self.sale.items.get()
        page = self.client.get(reverse("sales:return_create", args=[self.sale.pk]))
        self.assertContains(page, "Void Sale")
        resp = self.client.post(
            reverse("sales:return_create", args=[self.sale.pk]),
            {
                f"qty_{item.pk}": "1", f"condition_{item.pk}": "restock", "new_product": [str(self.other.pk)],
                "new_qty": ["1"], "reason": "different model", "collected_method": "CASH", "amount_tendered": "20",
            },
        )
        ret = SaleReturn.objects.get()
        self.assertRedirects(resp, reverse("sales:return_detail", args=[ret.pk]) + "?new=1")
        slip = self.client.get(reverse("sales:return_detail", args=[ret.pk]))
        self.assertContains(slip, "EXCHANGE SLIP")
        self.assertContains(slip, "₱20.00")

    def test_void_through_the_page(self):
        resp = self.client.post(reverse("sales:sale_void", args=[self.sale.pk]), {"reason": "customer left"})
        ret = SaleReturn.objects.get()
        self.assertRedirects(resp, reverse("sales:return_detail", args=[ret.pk]) + "?new=1")
        receipt = self.client.get(reverse("sales:receipt", args=[self.sale.pk]))
        self.assertContains(receipt, "VOIDED")

    def test_only_permitted_roles(self):
        self.client.force_login(make_user(User.Roles.INVENTORY))
        self.assertEqual(self.client.get(reverse("sales:return_create", args=[self.sale.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("sales:sale_void", args=[self.sale.pk]), {"reason": "x y z"}).status_code, 403)
        self.client.force_login(make_user(User.Roles.OWNER))
        self.assertEqual(self.client.get(reverse("sales:return_list")).status_code, 200)  # sees all, cannot process
        self.assertEqual(self.client.get(reverse("sales:return_create", args=[self.sale.pk])).status_code, 403)

    def test_owner_is_notified(self):
        owner = make_user(User.Roles.OWNER)
        returns.process_return(self.sale, returns=[(self.sale.items.get().pk, 1, True)], reason="defective", user=self.cashier)
        note = owner.notifications.order_by("-id").first()
        self.assertIn("Return", note.title)
        self.assertIn("defective", note.message)
