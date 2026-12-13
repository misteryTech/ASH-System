"""Automatic postings from sales, credit payments and stock."""

import datetime

from django.core.exceptions import ValidationError
from django.test import TestCase

from apps.accounting import services
from apps.accounting.models import AccountingSettings, JournalEntry, SupplierBill
from apps.accounts.models import User
from apps.inventory.stock_fifo import MovementType, consume_from_batch, consume_stock_fifo, receive_stock
from apps.sales.models import Customer
from apps.sales.services import SaleError, create_sale, record_credit_payment

from .helpers import D, entry_for, last_month_day, lines, make_product, make_supplier, make_user, stocked, today

S = JournalEntry.SourceType


class SalePostingTests(TestCase):
    def setUp(self):
        self.cashier = make_user(User.Roles.CASHIER)
        self.product = stocked(qty=50, cost="40.00", price="100.00")

    def sell(self, qty=1, method="CASH", **extra):
        if method == "CASH":
            extra.setdefault("amount_tendered", D("100000"))
        return create_sale(cashier=self.cashier, lines=[(self.product.pk, qty)], payment_method=method, **extra)

    def test_cash_sale_posts_revenue_and_fifo_cost(self):
        sale = self.sell(3)
        entry = entry_for(S.SALE, sale.pk)
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        self.assertEqual(entry.date, today())
        self.assertEqual(entry.description, f"Sale {sale.receipt_number}")
        self.assertEqual(lines(entry), {
            "1010": (D("300.00"), 0), "4010": (0, D("300.00")),
            "5010": (D("120.00"), 0), "1200": (0, D("120.00")),
        })

    def test_each_payment_method_debits_its_account(self):
        expected = {"E_WALLET": "1030", "CARD": "1040"}
        for i, (method, code) in enumerate(expected.items()):
            sale = self.sell(1, method=method, payment_reference=f"REF-{i}-0001")
            self.assertEqual(lines(entry_for(S.SALE, sale.pk))[code], (D("100.00"), 0))

    def test_credit_sale_debits_receivable(self):
        customer = Customer.objects.create(name="Pedro", id_type="DRIVERS", id_number="N01", credit_limit=D("5000"))
        sale = self.sell(2, method="CREDIT", customer_id=customer.pk)
        self.assertEqual(lines(entry_for(S.SALE, sale.pk))["1100"], (D("200.00"), 0))

    def test_manual_discount_debits_sales_discounts_and_credits_gross_revenue(self):
        sale = self.sell(4, manual_discount={"type": "PERCENT", "value": "10", "reason": "Suki"})
        got = lines(entry_for(S.SALE, sale.pk))
        self.assertEqual(got["1010"], (D("360.00"), 0))
        self.assertEqual(got["4020"], (D("40.00"), 0))
        self.assertEqual(got["4010"], (0, D("400.00")))

    def test_vip_discount_is_posted_too(self):
        vip = Customer.objects.create(name="VIP", is_vip=True, discount_percent=D("5"))
        sale = self.sell(2, customer_id=vip.pk)
        got = lines(entry_for(S.SALE, sale.pk))
        self.assertEqual((got["1010"], got["4020"], got["4010"]), ((D("190.00"), 0), (D("10.00"), 0), (0, D("200.00"))))

    def test_fifo_cost_across_two_batches(self):
        product = make_product(cost_price="40.00", selling_price=D("100.00"))
        inv = make_user(User.Roles.INVENTORY)
        receive_stock(product=product, quantity=3, unit_cost=D("40.00"), date_received=today() - datetime.timedelta(days=5), user=inv)
        receive_stock(product=product, quantity=5, unit_cost=D("50.00"), date_received=today(), user=inv)
        sale = create_sale(cashier=self.cashier, lines=[(product.pk, 4)], payment_method="CASH", amount_tendered=D("400"))
        got = lines(entry_for(S.SALE, sale.pk))
        self.assertEqual(got["5010"], (D("170.00"), 0))  # 3 x 40 + 1 x 50
        self.assertEqual(got["1200"], (0, D("170.00")))
        self.assertEqual(sale.cost_total, D("170.00"))

    def test_vat_registered_splits_output_vat(self):
        s = AccountingSettings.load()
        s.vat_registered = True
        s.save()
        sale = self.sell(1)  # 100.00 VAT-inclusive at 12%
        got = lines(entry_for(S.SALE, sale.pk))
        self.assertEqual(got["2100"], (0, D("10.71")))
        self.assertEqual(got["4010"], (0, D("89.29")))
        self.assertEqual(got["1010"], (D("100.00"), 0))

    def test_no_vat_when_not_registered(self):
        sale = self.sell(1)
        self.assertNotIn("2100", lines(entry_for(S.SALE, sale.pk)))

    def test_sale_in_a_closed_period_is_refused_and_rolled_back(self):
        period = services.period_for(today())
        period.status = period.Status.CLOSED
        period.save()
        with self.assertRaisesMessage(SaleError, "closed"):
            self.sell(1)
        self.product.refresh_from_db()
        self.assertEqual(self.product.quantity_on_hand, 50)


class CreditPaymentPostingTests(TestCase):
    def test_payment_debits_cash_or_clearing_and_credits_receivable(self):
        customer = Customer.objects.create(name="Juan", id_type="UMID", id_number="1", credit_limit=D("1000"), credit_balance=D("500"))
        cash = record_credit_payment(customer=customer, amount="200", method="CASH")
        gcash = record_credit_payment(customer=customer, amount="100", method="E_WALLET", reference="GC123456")
        self.assertEqual(lines(entry_for(S.CREDIT_PAYMENT, cash.pk)), {"1010": (D("200.00"), 0), "1100": (0, D("200.00"))})
        self.assertEqual(lines(entry_for(S.CREDIT_PAYMENT, gcash.pk)), {"1030": (D("100.00"), 0), "1100": (0, D("100.00"))})


class StockPostingTests(TestCase):
    def setUp(self):
        self.user = make_user(User.Roles.INVENTORY)
        self.supplier = make_supplier()

    def receive(self, product=None, qty=10, cost="25.00", **extra):
        product = product or make_product(cost_price=cost)
        return receive_stock(product=product, quantity=qty, unit_cost=D(cost), date_received=today(), user=self.user, **extra)

    def test_paid_now_credits_cash(self):
        batch = self.receive()
        self.assertEqual(lines(entry_for(S.STOCK_RECEIPT, batch.pk)), {"1200": (D("250.00"), 0), "1010": (0, D("250.00"))})
        self.assertFalse(SupplierBill.objects.exists())

    def test_on_account_credits_payable_and_creates_bill(self):
        due = today() + datetime.timedelta(days=15)
        batch = self.receive(supplier=self.supplier, invoice_number="INV-9", payment_terms="ON_ACCOUNT", due_date=due)
        self.assertEqual(lines(entry_for(S.STOCK_RECEIPT, batch.pk)), {"1200": (D("250.00"), 0), "2010": (0, D("250.00"))})
        bill = SupplierBill.objects.get()
        self.assertEqual((bill.amount, bill.due_date, bill.status, bill.bill_number), (D("250.00"), due, "UNPAID", "INV-9"))
        self.assertEqual(list(bill.batches.all()), [batch])

        # A second delivery on the same invoice goes on the same bill.
        second = self.receive(qty=2, cost="30.00", supplier=self.supplier, invoice_number="INV-9", payment_terms="ON_ACCOUNT")
        bill.refresh_from_db()
        self.assertEqual(bill.amount, D("310.00"))
        self.assertEqual(set(bill.batches.all()), {batch, second})

    def test_on_account_without_supplier_is_refused(self):
        product = make_product(cost_price="25.00")
        with self.assertRaises(ValidationError):
            self.receive(product=product, payment_terms="ON_ACCOUNT")
        product.refresh_from_db()
        self.assertEqual(product.quantity_on_hand, 0)

    def test_backdated_receipt_into_closed_period_is_refused(self):
        period = services.period_for(last_month_day())
        services.close_period(period, self.user)
        product = make_product(cost_price="25.00")
        with self.assertRaises(ValidationError):
            receive_stock(product=product, quantity=1, unit_cost=D("25.00"), date_received=last_month_day(), user=self.user)
        self.assertFalse(product.batches.exists())

    def test_opening_balance_batch_is_not_posted(self):
        product = make_product(cost_price="25.00", quantity_on_hand=5)  # stock from before FIFO
        self.receive(product=product, qty=1)
        self.assertEqual(product.batches.filter(is_opening_balance=True).count(), 1)
        self.assertEqual(JournalEntry.objects.filter(source_type=S.STOCK_RECEIPT).count(), 1)

    def test_damaged_stock_posts_inventory_loss_at_batch_cost(self):
        batch = self.receive(qty=10, cost="25.00")
        consume_from_batch(batch, 2, MovementType.DAMAGED, user=self.user, remarks="Dropped")
        entry = JournalEntry.objects.get(source_type=S.STOCK_LOSS)
        self.assertEqual(lines(entry), {"5020": (D("50.00"), 0), "1200": (0, D("50.00"))})

    def test_adjustment_across_batches_is_one_entry(self):
        product = make_product(cost_price="10.00")
        self.receive(product=product, qty=2, cost="10.00")
        self.receive(product=product, qty=2, cost="20.00")
        consume_stock_fifo(product, 3, MovementType.ADJUSTMENT, user=self.user)
        entry = JournalEntry.objects.get(source_type=S.STOCK_LOSS)
        self.assertEqual(lines(entry)["5020"], (D("40.00"), 0))  # 2 x 10 + 1 x 20

    def test_return_to_supplier_reduces_payable(self):
        batch = self.receive(qty=4, cost="25.00", supplier=self.supplier, payment_terms="ON_ACCOUNT")
        consume_from_batch(batch, 1, MovementType.RETURN_TO_SUPPLIER, user=self.user)
        entry = JournalEntry.objects.get(source_type=S.STOCK_LOSS)
        self.assertEqual(lines(entry), {"2010": (D("25.00"), 0), "1200": (0, D("25.00"))})

    def test_sales_are_not_posted_as_losses(self):
        product = stocked(qty=3)
        create_sale(cashier=make_user(User.Roles.CASHIER), lines=[(product.pk, 1)], payment_method="CASH", amount_tendered=D("100"))
        self.assertFalse(JournalEntry.objects.filter(source_type=S.STOCK_LOSS).exists())

    def test_add_stock_page_on_account(self):
        product = make_product(cost_price="25.00", selling_price=D("99.00"))
        self.client.force_login(self.user)
        self.client.post(f"/inventory/products/{product.pk}/add-stock/", {
            "quantity": 4, "unit_cost": "25.00", "date_received": today().isoformat(), "supplier": self.supplier.pk,
            "payment_terms": "ON_ACCOUNT", "due_date": (today() + datetime.timedelta(days=7)).isoformat(),
        })
        batch = product.batches.get()
        self.assertEqual(lines(entry_for(S.STOCK_RECEIPT, batch.pk))["2010"], (0, D("100.00")))
        self.assertEqual(SupplierBill.objects.get().amount, D("100.00"))


class OtherPostingTests(TestCase):
    def setUp(self):
        self.user = make_user(User.Roles.ACCOUNTING)

    def test_expense_posts_and_void_reverses(self):
        from .helpers import acct

        expense = services.record_expense(date=today(), account=acct("6020"), amount="1500", paid_from="BANK",
                                          payee="Meralco", user=self.user)
        entry = entry_for(S.EXPENSE, expense.pk)
        self.assertEqual(lines(entry), {"6020": (D("1500.00"), 0), "1020": (0, D("1500.00"))})
        services.void_expense(expense, self.user, "Duplicate")
        entry.refresh_from_db()
        self.assertEqual(entry.status, JournalEntry.Status.REVERSED)
        self.assertEqual(lines(entry.reversed_by), {"6020": (0, D("1500.00")), "1020": (D("1500.00"), 0)})

    def test_supplier_bill_and_partial_payments(self):
        from .helpers import acct

        bill = services.create_bill(supplier=make_supplier(), bill_number="B-1", bill_date=today(), due_date=today(),
                                    amount="1000", debit_account=acct("6060"), user=self.user)
        self.assertEqual(lines(entry_for(S.SUPPLIER_BILL, bill.pk)), {"6060": (D("1000.00"), 0), "2010": (0, D("1000.00"))})
        payment = services.pay_bill(bill=bill, date=today(), amount="400", paid_from="CASH", user=self.user)
        bill.refresh_from_db()
        self.assertEqual((bill.status, bill.balance), ("PARTIAL", D("600.00")))
        self.assertEqual(lines(entry_for(S.SUPPLIER_PAYMENT, payment.pk)), {"2010": (D("400.00"), 0), "1010": (0, D("400.00"))})
        with self.assertRaisesMessage(Exception, "Only ₱600.00 is left"):
            services.pay_bill(bill=bill, date=today(), amount="700", paid_from="BANK", user=self.user)
        services.pay_bill(bill=bill, date=today(), amount="600", paid_from="BANK", user=self.user)
        bill.refresh_from_db()
        self.assertEqual(bill.status, "PAID")

    def test_capital_drawings_and_transfer(self):
        cap = services.record_owner_transaction(kind="CAPITAL", date=today(), amount="10000", fund="cash_in_bank", user=self.user)
        draw = services.record_owner_transaction(kind="DRAWINGS", date=today(), amount="500", fund="cash_on_hand", user=self.user)
        move = services.record_owner_transaction(kind="TRANSFER", date=today(), amount="2000", fund="cash_on_hand",
                                                 to_fund="cash_in_bank", user=self.user)
        self.assertEqual(lines(cap), {"1020": (D("10000.00"), 0), "3010": (0, D("10000.00"))})
        self.assertEqual(lines(draw), {"3020": (D("500.00"), 0), "1010": (0, D("500.00"))})
        self.assertEqual(lines(move), {"1020": (D("2000.00"), 0), "1010": (0, D("2000.00"))})

    def test_opening_balances_only_once(self):
        from .helpers import acct

        lines_in = [(acct("1010"), "5000", 0, ""), (acct("1200"), "20000", 0, ""), (acct("3010"), 0, "25000", "")]
        entry = services.save_opening_balances(date=today(), lines=lines_in, user=self.user)
        self.assertEqual(entry.source_type, S.OPENING)
        self.assertEqual(entry.status, JournalEntry.Status.POSTED)
        with self.assertRaisesMessage(Exception, "already posted"):
            services.save_opening_balances(date=today(), lines=lines_in, user=self.user)
