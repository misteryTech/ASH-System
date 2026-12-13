"""Financial reports. Every function returns a dict with:

    title, period_label, headers, rows (lists of plain values for CSV/Excel),
    totals (a row or None) and report-specific data for the HTML page.

Figures come from posted journal entries (reversed originals still count:
their reversal cancels them out). Drafts never count.
"""

import datetime
from collections import OrderedDict, defaultdict
from decimal import Decimal

from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from apps.inventory.reporting import format_period_label

from .models import Account, AccountingSettings, CashClosing, JournalEntry, JournalLine, SupplierBill, SupplierPayment
from .services import account_balances

ZERO = Decimal("0.00")
COUNTED = (JournalEntry.Status.POSTED, JournalEntry.Status.REVERSED)
AGING_BUCKETS = ["Current", "1–30", "31–60", "61–90", "Over 90"]


def _bucket(days):
    if days <= 0:
        return 0
    if days <= 30:
        return 1
    if days <= 60:
        return 2
    if days <= 90:
        return 3
    return 4


def _accounts():
    return list(Account.objects.all().order_by("code"))


# ---------------------------------------------------------------- trial balance


def trial_balance(date_from, date_to):
    """Ending balance of every account as of date_to (debit or credit
    column), with the period's movement from date_from."""
    ending = account_balances(None, date_to)
    movement = account_balances(date_from, date_to) if date_from else ending
    rows, data = [], []
    total_debit = total_credit = ZERO
    for account in _accounts():
        d, c = ending.get(account.pk, (ZERO, ZERO))
        md, mc = movement.get(account.pk, (ZERO, ZERO))
        if not (d or c or md or mc):
            continue
        net = d - c
        debit, credit = (net, ZERO) if net >= 0 else (ZERO, -net)
        total_debit += debit
        total_credit += credit
        data.append({"account": account, "period_debit": md, "period_credit": mc, "debit": debit, "credit": credit})
        rows.append([account.code, account.name, account.get_type_display(), md, mc, debit, credit])
    return {
        "title": "Trial Balance",
        "period_label": f"As of {date_to:%b %d, %Y}" + (f" (activity from {date_from:%b %d, %Y})" if date_from else ""),
        "headers": ["Code", "Account", "Type", "Period debits", "Period credits", "Debit balance", "Credit balance"],
        "rows": rows,
        "totals": ["", "Total", "", sum((r["period_debit"] for r in data), ZERO), sum((r["period_credit"] for r in data), ZERO), total_debit, total_credit],
        "lines": data,
        "total_debit": total_debit,
        "total_credit": total_credit,
        "balanced": total_debit == total_credit,
    }


# ---------------------------------------------------------------- income statement


def income_statement(date_from, date_to):
    """Sales Revenue − Sales Discounts = Net Sales; − COGS = Gross Profit;
    + other income − other expenses = Net Income."""
    s = AccountingSettings.load()
    balances = account_balances(date_from, date_to)

    def credit_minus_debit(account):
        d, c = balances.get(account.pk, (ZERO, ZERO))
        return c - d

    # Signs are fixed by the statement line, not the account's normal
    # balance, so every revenue and expense account lands in net income.
    revenue = credit_minus_debit(s.sales_revenue)
    discounts = -credit_minus_debit(s.sales_discounts)
    net_sales = revenue - discounts
    cogs = -credit_minus_debit(s.cost_of_goods_sold)
    gross_profit = net_sales - cogs
    special = {s.sales_revenue_id, s.sales_discounts_id, s.cost_of_goods_sold_id}
    other_income, expenses = [], []
    for account in _accounts():
        if account.pk in special or account.pk not in balances:
            continue
        if account.type == Account.Type.REVENUE:
            value = credit_minus_debit(account)
            if value:
                other_income.append((account, value))
        elif account.type == Account.Type.EXPENSE:
            value = -credit_minus_debit(account)
            if value:
                expenses.append((account, value))
    total_other_income = sum((v for _, v in other_income), ZERO)
    total_expenses = sum((v for _, v in expenses), ZERO)
    net_income = gross_profit + total_other_income - total_expenses

    rows = [
        ["Sales Revenue", revenue],
        ["Less: Sales Discounts", -discounts],
        ["Net Sales", net_sales],
        ["Less: Cost of Goods Sold", -cogs],
        ["Gross Profit", gross_profit],
    ]
    rows += [[f"Other income: {a}", v] for a, v in other_income]
    rows += [[f"Expense: {a}", -v] for a, v in expenses]
    rows.append(["Total Operating Expenses", -total_expenses])
    rows.append(["Net Income", net_income])
    return {
        "title": "Income Statement",
        "period_label": format_period_label(date_from, date_to),
        "headers": ["Line", "Amount"],
        "rows": rows,
        "totals": None,
        "revenue": revenue, "discounts": discounts, "net_sales": net_sales, "cogs": cogs,
        "gross_profit": gross_profit, "other_income": other_income, "total_other_income": total_other_income,
        "expenses": expenses, "total_expenses": total_expenses, "net_income": net_income,
        "settings": s,
    }


def net_income(date_from, date_to):
    return income_statement(date_from, date_to)["net_income"]


# ---------------------------------------------------------------- balance sheet


def balance_sheet(as_of):
    """Assets = Liabilities + Equity. Net income of the current year (Jan 1 to
    as_of) is shown under equity; earlier years' income not yet moved to
    Retained Earnings is shown as 'Prior years' earnings'."""
    balances = account_balances(None, as_of)
    sections = {Account.Type.ASSET: [], Account.Type.LIABILITY: [], Account.Type.EQUITY: []}
    for account in _accounts():
        if account.type not in sections or account.pk not in balances:
            continue
        d, c = balances[account.pk]
        # Contra accounts (e.g. Owner's Drawings) show as negatives in their section.
        natural_debit = Account.NATURAL_BALANCE[account.type] == Account.Balance.DEBIT
        value = (d - c) if natural_debit else (c - d)
        if value:
            sections[account.type].append((account, value))
    year_start = datetime.date(as_of.year, 1, 1)
    current_income = net_income(year_start, as_of)
    prior_income = net_income(None, year_start - datetime.timedelta(days=1))

    total_assets = sum((v for _, v in sections[Account.Type.ASSET]), ZERO)
    total_liabilities = sum((v for _, v in sections[Account.Type.LIABILITY]), ZERO)
    total_equity = sum((v for _, v in sections[Account.Type.EQUITY]), ZERO) + current_income + prior_income
    rows = [["ASSETS", ""]] + [[str(a), v] for a, v in sections[Account.Type.ASSET]]
    rows += [["Total Assets", total_assets], ["LIABILITIES", ""]]
    rows += [[str(a), v] for a, v in sections[Account.Type.LIABILITY]]
    rows += [["Total Liabilities", total_liabilities], ["EQUITY", ""]]
    rows += [[str(a), v] for a, v in sections[Account.Type.EQUITY]]
    if prior_income:
        rows.append(["Prior years' earnings (not yet closed to Retained Earnings)", prior_income])
    rows.append([f"Net income {as_of.year} (to date)", current_income])
    rows += [["Total Equity", total_equity], ["Total Liabilities and Equity", total_liabilities + total_equity]]
    return {
        "title": "Balance Sheet",
        "period_label": f"As of {as_of:%b %d, %Y}",
        "headers": ["Line", "Amount"],
        "rows": rows,
        "totals": None,
        "assets": sections[Account.Type.ASSET],
        "liabilities": sections[Account.Type.LIABILITY],
        "equity": sections[Account.Type.EQUITY],
        "current_income": current_income,
        "prior_income": prior_income,
        "total_assets": total_assets,
        "total_liabilities": total_liabilities,
        "total_equity": total_equity,
        "total_liabilities_equity": total_liabilities + total_equity,
        "balanced": total_assets == total_liabilities + total_equity,
        "year": as_of.year,
    }


# ---------------------------------------------------------------- general ledger


def general_ledger(account, date_from, date_to):
    opening = ZERO
    if date_from:
        d, c = account_balances(None, date_from - datetime.timedelta(days=1)).get(account.pk, (ZERO, ZERO))
        opening = account.signed(d, c)
    lines = (
        JournalLine.objects.filter(account=account, entry__status__in=COUNTED)
        .select_related("entry")
        .order_by("entry__date", "entry__id", "id")
    )
    if date_from:
        lines = lines.filter(entry__date__gte=date_from)
    if date_to:
        lines = lines.filter(entry__date__lte=date_to)
    running = opening
    data, rows = [], []
    for line in lines:
        running += account.signed(line.debit, line.credit)
        data.append({"line": line, "entry": line.entry, "balance": running})
        rows.append([line.entry.date, line.entry.entry_number, line.entry.description, line.memo,
                     line.debit or "", line.credit or "", running])
    total_debit = sum((d["line"].debit for d in data), ZERO)
    total_credit = sum((d["line"].credit for d in data), ZERO)
    return {
        "title": f"General Ledger — {account}",
        "period_label": format_period_label(date_from, date_to),
        "headers": ["Date", "Entry", "Description", "Memo", "Debit", "Credit", "Balance"],
        "rows": [["", "", "Opening balance", "", "", "", opening]] + rows,
        "totals": ["", "", "Closing balance", "", total_debit, total_credit, running],
        "account": account,
        "opening": opening,
        "lines": data,
        "closing": running,
        "total_debit": total_debit,
        "total_credit": total_credit,
    }


# ---------------------------------------------------------------- daily sales


def _day_start(date):
    return timezone.make_aware(datetime.datetime.combine(date, datetime.time.min))


def daily_sales(date_from, date_to):
    """Sales per day by payment method (same totals as Sales History)."""
    from apps.sales.models import Sale

    sales = Sale.objects.filter(voided_at__isnull=True)
    if date_from:
        sales = sales.filter(created_at__gte=_day_start(date_from))
    if date_to:
        sales = sales.filter(created_at__lt=_day_start(date_to + datetime.timedelta(days=1)))
    methods = list(Sale.PaymentMethod.choices)
    days = OrderedDict()
    for sale in sales.order_by("created_at").only("created_at", "payment_method", "total", "cost_total", "discount_amount"):
        day = timezone.localdate(sale.created_at)
        row = days.setdefault(day, {"count": 0, "by_method": defaultdict(lambda: ZERO), "total": ZERO, "cost": ZERO, "discounts": ZERO})
        row["count"] += 1
        row["by_method"][sale.payment_method] += sale.total
        row["total"] += sale.total
        row["cost"] += sale.cost_total
        row["discounts"] += sale.discount_amount
    rows, data = [], []
    totals = {"count": 0, "by_method": defaultdict(lambda: ZERO), "total": ZERO, "cost": ZERO, "discounts": ZERO}
    for day, row in days.items():
        values = [row["by_method"][m] for m, _ in methods]
        data.append({"day": day, "count": row["count"], "methods": values, "discounts": row["discounts"],
                     "total": row["total"], "profit": row["total"] - row["cost"]})
        rows.append([day, row["count"], *values, row["discounts"], row["total"], row["total"] - row["cost"]])
        totals["count"] += row["count"]
        for m, _ in methods:
            totals["by_method"][m] += row["by_method"][m]
        totals["total"] += row["total"]
        totals["cost"] += row["cost"]
        totals["discounts"] += row["discounts"]
    total_methods = [totals["by_method"][m] for m, _ in methods]
    return {
        "title": "Daily Sales Summary",
        "period_label": format_period_label(date_from, date_to),
        "headers": ["Date", "Sales", *[label for _, label in methods], "Discounts", "Total", "Gross profit"],
        "rows": rows,
        "totals": ["Total", totals["count"], *total_methods, totals["discounts"], totals["total"], totals["total"] - totals["cost"]],
        "methods": [label for _, label in methods],
        "days": data,
        "total_count": totals["count"],
        "total_methods": total_methods,
        "total_discounts": totals["discounts"],
        "grand_total": totals["total"],
        "gross_profit": totals["total"] - totals["cost"],
    }


# ---------------------------------------------------------------- receivables


def receivable_items(as_of):
    """Per customer with a store-credit balance on `as_of`: the unpaid
    charges after payments are applied to the oldest charges first.
    [{"customer", "balance", "items": [{"key","label","date","amount"}], "oldest_unpaid"}]"""
    from apps.sales.models import CreditPayment, Customer, Sale, SaleReturn

    end = _day_start(as_of + datetime.timedelta(days=1))
    today = timezone.localdate()
    result = []
    customers = Customer.objects.filter(
        id__in=set(Sale.objects.filter(payment_method="CREDIT", created_at__lt=end, voided_at__isnull=True).values_list("customer_id", flat=True))
        | set(Customer.objects.filter(credit_balance__gt=0).values_list("id", flat=True))
    ).order_by("name")
    for customer in customers:
        charges = [
            {"key": f"sale{s.pk}", "label": s.receipt_number, "date": timezone.localdate(s.created_at), "amount": s.total,
             "sale_id": s.pk}
            for s in Sale.objects.filter(customer=customer, payment_method="CREDIT", created_at__lt=end, voided_at__isnull=True).order_by("created_at", "id")
        ]
        paid = CreditPayment.objects.filter(customer=customer, created_at__lt=end).aggregate(t=Sum("amount"))["t"] or ZERO
        # Returns refunded onto the account lower what the customer owes, like a payment.
        paid += SaleReturn.objects.filter(
            sale__customer=customer, refund_method="CREDIT", created_at__lt=end
        ).exclude(kind=SaleReturn.Kind.VOID).aggregate(t=Sum("refund_amount"))["t"] or ZERO
        if as_of >= today:
            # A balance not explained by sales and payments (e.g. carried over
            # before the POS) is shown as an opening balance.
            unexplained = customer.credit_balance - (sum((c["amount"] for c in charges), ZERO) - paid)
            if unexplained > 0:
                charges.insert(0, {"key": "opening", "label": "Opening balance",
                                   "date": timezone.localdate(customer.created_at), "amount": unexplained, "sale_id": None})
        unpaid = []
        for charge in charges:
            applied = min(paid, charge["amount"])
            paid -= applied
            left = charge["amount"] - applied
            if left > 0:
                unpaid.append({**charge, "amount": left})
        balance = sum((c["amount"] for c in unpaid), ZERO)
        if balance > 0:
            result.append({"customer": customer, "balance": balance, "items": unpaid,
                           "oldest_unpaid": unpaid[0] if unpaid else None})
    return result


def ar_aging(as_of):
    data, rows = [], []
    totals = [ZERO] * len(AGING_BUCKETS)
    for item in receivable_items(as_of):
        buckets = [ZERO] * len(AGING_BUCKETS)
        for charge in item["items"]:
            buckets[_bucket((as_of - charge["date"]).days)] += charge["amount"]
        totals = [t + b for t, b in zip(totals, buckets)]
        customer = item["customer"]
        data.append({"customer": customer, "buckets": buckets, "balance": item["balance"]})
        rows.append([customer.name, customer.phone, customer.credit_limit, *buckets, item["balance"]])
    return {
        "title": "Accounts Receivable Aging",
        "period_label": f"As of {as_of:%b %d, %Y} (days since the charge)",
        "headers": ["Customer", "Phone", "Credit limit", *AGING_BUCKETS, "Balance"],
        "rows": rows,
        "totals": ["Total", "", "", *totals, sum(totals, ZERO)],
        "buckets": AGING_BUCKETS,
        "customers": data,
        "bucket_totals": totals,
        "grand_total": sum(totals, ZERO),
    }


def customer_credit(show="credit", query=""):
    """Every customer's store-credit limit (the set amount), what they owe
    and the credit they have left, as of now.
    show: "credit" = customers with a limit or a balance (default),
    "owing" = only those who owe, "all" = every customer."""
    from django.db.models import Max, Q

    from apps.sales.models import Customer

    customers = Customer.objects.all()
    if show == "owing":
        customers = customers.filter(credit_balance__gt=0)
    elif show != "all":
        customers = customers.filter(Q(credit_limit__gt=0) | Q(credit_balance__gt=0))
    if query:
        customers = customers.filter(Q(name__icontains=query) | Q(phone__icontains=query) | Q(id_number__icontains=query))
    customers = list(customers.annotate(last_payment=Max("credit_payments__created_at")).order_by("-credit_balance", "name"))
    today = timezone.localdate()
    oldest = {item["customer"].pk: item["oldest_unpaid"] for item in receivable_items(today)}
    data, rows = [], []
    for c in customers:
        remaining = c.credit_limit - c.credit_balance
        used = (c.credit_balance / c.credit_limit * 100) if c.credit_limit else None
        unpaid = oldest.get(c.pk)
        days = (today - unpaid["date"]).days if unpaid else None
        if c.credit_limit <= 0 and c.credit_balance <= 0:
            status = "No credit"
        elif remaining < 0:
            status = "Over limit"
        elif not c.is_active:
            status = "Inactive"
        elif not c.has_id_on_file:
            status = "No ID on file"
        elif used is not None and used >= 80:
            status = "Near limit"
        else:
            status = "OK"
        last_payment = timezone.localdate(c.last_payment) if c.last_payment else None
        data.append({"customer": c, "limit": c.credit_limit, "owes": c.credit_balance, "remaining": remaining,
                     "used": used, "days": days, "status": status, "last_payment": last_payment})
        rows.append([c.name, c.phone, c.get_id_type_display() if c.id_type else "", c.credit_limit, c.credit_balance,
                     remaining, round(used, 1) if used is not None else "", last_payment or "",
                     days if days is not None else "", status])
    totals = {
        "limit": sum((d["limit"] for d in data), ZERO),
        "owes": sum((d["owes"] for d in data), ZERO),
        "remaining": sum((max(d["remaining"], ZERO) for d in data), ZERO),
    }
    return {
        "title": "Customer Credit",
        "period_label": f"As of {today:%b %d, %Y}",
        "headers": ["Customer", "Phone", "ID", "Credit limit", "Owes", "Credit remaining", "Used %",
                    "Last payment", "Oldest unpaid (days)", "Status"],
        "rows": rows,
        "totals": ["Total", "", "", totals["limit"], totals["owes"], totals["remaining"], "", "", "", ""],
        "customers": data,
        "total_limit": totals["limit"],
        "total_owes": totals["owes"],
        "total_remaining": totals["remaining"],
        "count": len(data),
        "owing_count": sum(1 for d in data if d["owes"] > 0),
        "over_limit_count": sum(1 for d in data if d["status"] == "Over limit"),
    }


# ---------------------------------------------------------------- payables


def ap_aging(as_of):
    """Unpaid supplier bills on `as_of`, by days past their due date."""
    per_supplier = OrderedDict()
    bills = SupplierBill.objects.select_related("supplier").filter(bill_date__lte=as_of).order_by("supplier__name", "due_date")
    paid_by_bill = {
        row["bill_id"]: row["t"]
        for row in SupplierPayment.objects.filter(date__lte=as_of).values("bill_id").annotate(t=Sum("amount"))
    }
    for bill in bills:
        balance = bill.amount - (paid_by_bill.get(bill.pk) or ZERO)
        if balance <= 0:
            continue
        entry = per_supplier.setdefault(bill.supplier_id, {"supplier": bill.supplier, "buckets": [ZERO] * len(AGING_BUCKETS), "bills": []})
        entry["buckets"][_bucket((as_of - bill.due_date).days)] += balance
        entry["bills"].append((bill, balance))
    data, rows = [], []
    totals = [ZERO] * len(AGING_BUCKETS)
    for entry in per_supplier.values():
        balance = sum(entry["buckets"], ZERO)
        totals = [t + b for t, b in zip(totals, entry["buckets"])]
        data.append({**entry, "balance": balance})
        rows.append([entry["supplier"].name, len(entry["bills"]), *entry["buckets"], balance])
    return {
        "title": "Accounts Payable Aging",
        "period_label": f"As of {as_of:%b %d, %Y} (days past due)",
        "headers": ["Supplier", "Bills", *AGING_BUCKETS, "Balance"],
        "rows": rows,
        "totals": ["Total", sum(len(d["bills"]) for d in data), *totals, sum(totals, ZERO)],
        "buckets": AGING_BUCKETS,
        "suppliers": data,
        "bucket_totals": totals,
        "grand_total": sum(totals, ZERO),
    }


# ---------------------------------------------------------------- expenses


def expense_summary(date_from, date_to):
    """Expense accounts (not Cost of Goods Sold) by month."""
    s = AccountingSettings.load()
    lines = JournalLine.objects.filter(
        entry__status__in=COUNTED, account__type=Account.Type.EXPENSE
    ).exclude(account=s.cost_of_goods_sold)
    if date_from:
        lines = lines.filter(entry__date__gte=date_from)
    if date_to:
        lines = lines.filter(entry__date__lte=date_to)
    grouped = (
        lines.annotate(month=TruncMonth("entry__date"))
        .values("account_id", "month")
        .annotate(d=Sum("debit"), c=Sum("credit"))
        .order_by("month")
    )
    months = sorted({row["month"] for row in grouped})
    accounts = {a.pk: a for a in Account.objects.filter(pk__in={row["account_id"] for row in grouped})}
    table = defaultdict(lambda: defaultdict(lambda: ZERO))
    for row in grouped:
        table[row["account_id"]][row["month"]] += (row["d"] or ZERO) - (row["c"] or ZERO)
    data, rows = [], []
    month_totals = [ZERO] * len(months)
    for account in sorted(accounts.values(), key=lambda a: a.code):
        values = [table[account.pk][m] for m in months]
        month_totals = [t + v for t, v in zip(month_totals, values)]
        data.append({"account": account, "values": values, "total": sum(values, ZERO)})
        rows.append([account.code, account.name, *values, sum(values, ZERO)])
    labels = [m.strftime("%b %Y") for m in months]
    return {
        "title": "Expense Summary",
        "period_label": format_period_label(date_from, date_to),
        "headers": ["Code", "Account", *labels, "Total"],
        "rows": rows,
        "totals": ["", "Total", *month_totals, sum(month_totals, ZERO)],
        "months": labels,
        "accounts": data,
        "month_totals": month_totals,
        "grand_total": sum(month_totals, ZERO),
    }


# ---------------------------------------------------------------- cash closings


def cash_closing_history(date_from, date_to, cashier=None):
    closings = CashClosing.objects.all().order_by("-date", "cashier_name")
    if date_from:
        closings = closings.filter(date__gte=date_from)
    if date_to:
        closings = closings.filter(date__lte=date_to)
    if cashier is not None:
        closings = closings.filter(cashier=cashier)
    closings = list(closings)
    over = sum((c.difference for c in closings if c.difference > 0), ZERO)
    short = sum((-c.difference for c in closings if c.difference < 0), ZERO)
    rows = [
        [c.date, c.cashier_name, c.expected_cash, c.counted_cash, c.difference, c.status_label,
         c.ewallet_total, c.card_total, c.closed_by_name]
        for c in closings
    ]
    return {
        "title": "Cash Closing History",
        "period_label": format_period_label(date_from, date_to),
        "headers": ["Date", "Cashier", "Expected cash", "Counted cash", "Over / (short)", "Status", "E-wallet", "Card", "Closed by"],
        "rows": rows,
        "totals": ["Total", "", sum((c.expected_cash for c in closings), ZERO), sum((c.counted_cash for c in closings), ZERO),
                   over - short, "", sum((c.ewallet_total for c in closings), ZERO), sum((c.card_total for c in closings), ZERO), ""],
        "closings": closings,
        "total_over": over,
        "total_short": short,
        "count": len(closings),
    }


# ---------------------------------------------------------------- dashboard helpers


def month_to_date(today=None):
    today = today or timezone.localdate()
    start = today.replace(day=1)
    statement = income_statement(start, today)
    return {
        "net_sales": statement["net_sales"],
        "gross_profit": statement["gross_profit"],
        "expenses": statement["total_expenses"],
        "net_income": statement["net_income"],
        "start": start,
        "end": today,
    }


def sales_trend(days=30, today=None):
    """[(date, net sales)] for the last `days` days, from the Sale records."""
    from apps.sales.models import Sale

    today = today or timezone.localdate()
    start = today - datetime.timedelta(days=days - 1)
    totals = defaultdict(lambda: ZERO)
    for created, total in Sale.objects.filter(created_at__gte=_day_start(start), voided_at__isnull=True).values_list("created_at", "total"):
        totals[timezone.localdate(created)] += total
    return [(start + datetime.timedelta(days=i), totals[start + datetime.timedelta(days=i)]) for i in range(days)]


def payment_method_totals(date):
    from apps.sales.models import Sale

    start = _day_start(date)
    rows = (
        Sale.objects.filter(created_at__gte=start, created_at__lt=start + datetime.timedelta(days=1), voided_at__isnull=True)
        .values("payment_method")
        .annotate(total=Sum("total"), count=Count("id"))
    )
    found = {row["payment_method"]: row for row in rows}
    return [
        {"method": label, "total": (found.get(value) or {}).get("total") or ZERO, "count": (found.get(value) or {}).get("count") or 0}
        for value, label in Sale.PaymentMethod.choices
    ]
