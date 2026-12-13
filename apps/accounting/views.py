import datetime
from decimal import Decimal, InvalidOperation
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_date

from apps.accounts.models import User
from apps.accounts.permissions import Permission, has_full_access, user_can
from apps.inventory.models import Supplier
from apps.sales.models import CreditLimitRequest

from . import reports, services
from .exports import export_response
from .forms import (
    AccountForm,
    AccountingSettingsForm,
    BillForm,
    BillPaymentForm,
    ExpenseForm,
    OwnerTransactionForm,
    ReopenPeriodForm,
    VoidForm,
)
from .models import (
    DENOMINATIONS,
    Account,
    AccountingError,
    AccountingPeriod,
    AccountingSettings,
    CashClosing,
    Expense,
    JournalEntry,
    SupplierBill,
)

ZERO = Decimal("0.00")


# ---------------------------------------------------------------- access


def any_permission(*perms):
    """Allow the view when the user has at least one of the permissions."""

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(request, *args, **kwargs):
            if any(user_can(request.user, p, request) for p in perms):
                return view_func(request, *args, **kwargs)
            messages.error(request, "You do not have permission to access this page.")
            raise PermissionDenied

        return wrapped

    return decorator


def _can(request, perm):
    return user_can(request.user, perm, request)


def _error(request, exc):
    for text in getattr(exc, "messages", None) or [str(exc)]:
        messages.error(request, text)


def _form_errors(request, form):
    for field, errors in form.errors.items():
        label = form.fields[field].label if field in form.fields else ""
        for error in errors:
            messages.error(request, f"{label}: {error}" if label and field != "__all__" else error)


def _date_range(request, default="month"):
    """(date_from, date_to) from ?date_from=&date_to=; default this month to today."""
    today = timezone.localdate()
    date_from = parse_date(request.GET.get("date_from", "") or "") if request.GET.get("date_from") else None
    date_to = parse_date(request.GET.get("date_to", "") or "") if request.GET.get("date_to") else None
    if "date_from" not in request.GET and "date_to" not in request.GET:
        date_from = today.replace(day=1) if default == "month" else None
        date_to = today
    date_to = date_to or today
    if date_from and date_from > date_to:
        date_from, date_to = date_to, date_from
    return date_from, date_to


def _lines_from_post(request):
    """Journal lines from account[]/debit[]/credit[]/memo[] form fields."""
    accounts = {str(a.pk): a for a in Account.objects.all()}
    lines = []
    for account_id, debit, credit, memo in zip(
        request.POST.getlist("account"), request.POST.getlist("debit"),
        request.POST.getlist("credit"), request.POST.getlist("memo"),
    ):
        if not account_id and not (debit or credit):
            continue
        if account_id not in accounts:
            raise AccountingError("Choose an account on every line that has an amount.")
        try:
            debit = Decimal(debit or "0")
            credit = Decimal(credit or "0")
        except InvalidOperation:
            raise AccountingError("Enter amounts as numbers, e.g. 1500.00.")
        lines.append((accounts[account_id], debit, credit, memo))
    return lines


# ---------------------------------------------------------------- home


@any_permission(Permission.FIN_REPORTS_VIEW, Permission.EXPENSES_RECORD, Permission.PAYABLES_MANAGE,
                Permission.CASH_CLOSING_OWN, Permission.JOURNAL_MANUAL, Permission.ACCOUNTING_SETUP)
def index(request):
    if not _can(request, Permission.FIN_REPORTS_VIEW):
        # Cashiers and other single-task users go straight to their page.
        if _can(request, Permission.CASH_CLOSING_OWN):
            return redirect("accounting:cash_closing")
        if _can(request, Permission.EXPENSES_RECORD):
            return redirect("accounting:expense_list")
        if _can(request, Permission.PAYABLES_MANAGE):
            return redirect("accounting:bill_list")
        return redirect("accounting:account_list")
    return redirect("accounting:reports")


# ---------------------------------------------------------------- chart of accounts


@any_permission(Permission.FIN_REPORTS_VIEW, Permission.ACCOUNTING_SETUP)
def account_list(request):
    balances = services.account_balances()
    accounts = []
    for account in Account.objects.select_related("parent"):
        d, c = balances.get(account.pk, (ZERO, ZERO))
        accounts.append({"account": account, "balance": account.signed(d, c)})
    return render(request, "accounting/account_list.html", {
        "accounts": accounts,
        "can_setup": _can(request, Permission.ACCOUNTING_SETUP),
        "types": Account.Type.choices,
    })


@any_permission(Permission.ACCOUNTING_SETUP)
def account_form(request, pk=None):
    account = get_object_or_404(Account, pk=pk) if pk else None
    form = AccountForm(request.POST or None, instance=account)
    if request.method == "POST":
        if form.is_valid():
            saved = form.save()
            messages.success(request, f"Account {saved} saved.")
            return redirect("accounting:account_list")
        _form_errors(request, form)
    return render(request, "accounting/account_form.html", {"form": form, "account": account})


@any_permission(Permission.ACCOUNTING_SETUP)
def settings_view(request):
    settings_obj = AccountingSettings.load()
    form = AccountingSettingsForm(request.POST or None, instance=settings_obj)
    if request.method == "POST":
        if form.is_valid():
            obj = form.save(commit=False)
            obj.updated_by = request.user
            obj.save()
            messages.success(request, "Accounting settings saved. New postings use them right away.")
            return redirect("accounting:settings")
        _form_errors(request, form)
    mapping = [form[name] for name in AccountingSettings.MAPPING_FIELDS]
    return render(request, "accounting/settings.html", {"form": form, "mapping": mapping})


# ---------------------------------------------------------------- journal


@any_permission(Permission.FIN_REPORTS_VIEW)
def journal_list(request):
    entries = JournalEntry.objects.all()
    date_from, date_to = _date_range(request)
    if date_from:
        entries = entries.filter(date__gte=date_from)
    entries = entries.filter(date__lte=date_to)
    source = request.GET.get("source", "")
    if source in JournalEntry.SourceType.values:
        entries = entries.filter(source_type=source)
    status = request.GET.get("status", "")
    if status in JournalEntry.Status.values:
        entries = entries.filter(status=status)
    query = request.GET.get("q", "").strip()
    if query:
        entries = entries.filter(Q(entry_number__icontains=query) | Q(description__icontains=query) | Q(lines__memo__icontains=query)).distinct()
    entries = entries.annotate(total=Sum("lines__debit")).order_by("-date", "-id")
    page_obj = Paginator(entries, 30).get_page(request.GET.get("page"))
    return render(request, "accounting/journal_list.html", {
        "page_obj": page_obj, "date_from": date_from, "date_to": date_to, "source": source, "status": status,
        "query": query, "sources": JournalEntry.SourceType.choices, "statuses": JournalEntry.Status.choices,
        "can_manual": _can(request, Permission.JOURNAL_MANUAL),
    })


@any_permission(Permission.FIN_REPORTS_VIEW)
def journal_detail(request, pk):
    entry = get_object_or_404(JournalEntry.objects.select_related("reversal_of", "created_by", "posted_by"), pk=pk)
    lines = list(entry.lines.select_related("account"))
    total_debit = sum((line.debit for line in lines), ZERO)
    total_credit = sum((line.credit for line in lines), ZERO)
    can_manual = _can(request, Permission.JOURNAL_MANUAL)
    return render(request, "accounting/journal_detail.html", {
        "entry": entry, "lines": lines, "total_debit": total_debit, "total_credit": total_credit,
        "reversed_by": JournalEntry.objects.filter(reversal_of=entry).first(),
        "can_manual": can_manual,
        "can_reverse": can_manual and entry.status == JournalEntry.Status.POSTED and not entry.is_automatic
        and entry.source_type != JournalEntry.SourceType.REVERSAL,
        "today": timezone.localdate(),
    })


def _editor_context(entry=None, opening=False, lines=None, date=None, description=""):
    rows = lines if lines is not None else (
        [{"account_id": l.account_id, "debit": l.debit or "", "credit": l.credit or "", "memo": l.memo} for l in entry.lines.all()]
        if entry else []
    )
    while len(rows) < 4:
        rows.append({"account_id": "", "debit": "", "credit": "", "memo": ""})
    return {
        "entry": entry,
        "opening": opening,
        "rows": rows,
        "accounts": Account.objects.filter(is_active=True),
        "date": date or (entry.date if entry else timezone.localdate()),
        "description": description or (entry.description if entry else ("Opening balances" if opening else "")),
    }


def _posted_rows(request):
    return [
        {"account_id": int(a) if a.isdigit() else "", "debit": d, "credit": c, "memo": m}
        for a, d, c, m in zip(request.POST.getlist("account"), request.POST.getlist("debit"),
                              request.POST.getlist("credit"), request.POST.getlist("memo"))
    ]


@any_permission(Permission.JOURNAL_MANUAL)
def journal_create(request, pk=None):
    """New manual entry, or edit a draft (pk)."""
    entry = get_object_or_404(JournalEntry, pk=pk) if pk else None
    if entry is not None and (not entry.is_draft or entry.source_type not in (JournalEntry.SourceType.MANUAL,)):
        if entry.source_type == JournalEntry.SourceType.OPENING:
            return redirect("accounting:opening_balances")
        messages.error(request, f"{entry.entry_number} is posted and cannot be changed. Reverse it instead.")
        return redirect("accounting:journal_detail", pk=entry.pk)
    if request.method == "POST":
        date = parse_date(request.POST.get("date", "") or "")
        description = request.POST.get("description", "")
        post = request.POST.get("action") == "post"
        try:
            if date is None:
                raise AccountingError("Enter the entry date.")
            if date > timezone.localdate():
                raise AccountingError("The entry date cannot be in the future.")
            lines = _lines_from_post(request)
            if entry is None:
                entry = services.create_entry(date=date, description=description, lines=lines, user=request.user, post=post)
            else:
                services.replace_draft(entry, date=date, description=description, lines=lines)
                if post:
                    services.post_entry(entry, request.user)
        except AccountingError as exc:
            _error(request, exc)
            return render(request, "accounting/journal_form.html",
                          _editor_context(entry, lines=_posted_rows(request), date=date, description=description))
        messages.success(request, f"{entry.entry_number} {'posted' if post else 'saved as a draft'}.")
        return redirect("accounting:journal_detail", pk=entry.pk)
    return render(request, "accounting/journal_form.html", _editor_context(entry))


@any_permission(Permission.JOURNAL_MANUAL)
def journal_post(request, pk):
    entry = get_object_or_404(JournalEntry, pk=pk)
    if request.method == "POST":
        try:
            services.post_entry(entry, request.user)
            messages.success(request, f"{entry.entry_number} posted.")
        except AccountingError as exc:
            _error(request, exc)
    return redirect("accounting:journal_detail", pk=pk)


@any_permission(Permission.JOURNAL_MANUAL)
def journal_delete(request, pk):
    entry = get_object_or_404(JournalEntry, pk=pk)
    if request.method == "POST":
        try:
            number = entry.entry_number
            entry.delete()
            messages.success(request, f"Draft {number} deleted.")
            return redirect("accounting:journal_list")
        except AccountingError as exc:
            _error(request, exc)
    return redirect("accounting:journal_detail", pk=pk)


@any_permission(Permission.JOURNAL_MANUAL)
def journal_reverse(request, pk):
    entry = get_object_or_404(JournalEntry, pk=pk)
    if request.method == "POST":
        if entry.is_automatic:
            messages.error(request, "This entry comes from another module. Correct it there (e.g. void the expense).")
            return redirect("accounting:journal_detail", pk=pk)
        date = parse_date(request.POST.get("date", "") or "") or timezone.localdate()
        try:
            reversal = services.reverse_entry(entry, request.user, date=date, reason=request.POST.get("reason", ""))
            messages.success(request, f"{entry.entry_number} reversed by {reversal.entry_number}.")
            return redirect("accounting:journal_detail", pk=reversal.pk)
        except AccountingError as exc:
            _error(request, exc)
    return redirect("accounting:journal_detail", pk=pk)


@any_permission(Permission.JOURNAL_MANUAL)
def opening_balances(request):
    entry = services.opening_entry()
    if entry is not None and not entry.is_draft:
        messages.info(request, "Opening balances were already posted. Use a manual entry for corrections.")
        return redirect("accounting:journal_detail", pk=entry.pk)
    if request.method == "POST":
        date = parse_date(request.POST.get("date", "") or "")
        post = request.POST.get("action") == "post"
        try:
            if date is None:
                raise AccountingError("Enter the date of the opening balances.")
            entry = services.save_opening_balances(
                date=date, lines=_lines_from_post(request), user=request.user, post=post,
                description=request.POST.get("description", "") or "Opening balances",
            )
        except AccountingError as exc:
            _error(request, exc)
            return render(request, "accounting/journal_form.html",
                          _editor_context(entry, opening=True, lines=_posted_rows(request), date=date))
        messages.success(request, f"Opening balances {'posted' if post else 'saved as a draft'} ({entry.entry_number}).")
        return redirect("accounting:journal_detail", pk=entry.pk)
    return render(request, "accounting/journal_form.html", _editor_context(entry, opening=True))


@any_permission(Permission.JOURNAL_MANUAL)
def owner_transaction(request):
    form = OwnerTransactionForm(request.POST or None)
    if request.method == "POST":
        if form.is_valid():
            data = form.cleaned_data
            try:
                entry = services.record_owner_transaction(
                    kind=data["kind"], date=data["date"], amount=data["amount"], fund=data["fund"],
                    to_fund=data["to_fund"], description=data["description"], user=request.user,
                )
                messages.success(request, f"Recorded as {entry.entry_number}.")
                return redirect("accounting:journal_detail", pk=entry.pk)
            except AccountingError as exc:
                _error(request, exc)
        else:
            _form_errors(request, form)
    return render(request, "accounting/owner_transaction.html", {"form": form})


# ---------------------------------------------------------------- expenses


@any_permission(Permission.FIN_REPORTS_VIEW, Permission.EXPENSES_RECORD)
def expense_list(request):
    can_record = _can(request, Permission.EXPENSES_RECORD)
    form = ExpenseForm(request.POST or None, request.FILES or None)
    if request.method == "POST":
        if not can_record:
            raise PermissionDenied
        if form.is_valid():
            data = form.cleaned_data
            try:
                expense = services.record_expense(
                    date=data["date"], account=data["account"], amount=data["amount"], paid_from=data["paid_from"],
                    payee=data["payee"], reference=data["reference"], receipt_photo=data.get("receipt_photo"),
                    remarks=data["remarks"], drawer_cashier=data.get("drawer_cashier"), user=request.user,
                )
                messages.success(request, f"Expense of ₱{expense.amount:,.2f} to {expense.payee} recorded.")
                return redirect("accounting:expense_list")
            except AccountingError as exc:
                _error(request, exc)
        else:
            _form_errors(request, form)
    expenses = Expense.objects.select_related("account", "drawer_cashier")
    date_from, date_to = _date_range(request)
    if date_from:
        expenses = expenses.filter(date__gte=date_from)
    expenses = expenses.filter(date__lte=date_to)
    account_id = request.GET.get("account", "")
    if account_id.isdigit():
        expenses = expenses.filter(account_id=int(account_id))
    query = request.GET.get("q", "").strip()
    if query:
        expenses = expenses.filter(Q(payee__icontains=query) | Q(reference__icontains=query) | Q(remarks__icontains=query))
    total = expenses.filter(status=Expense.Status.POSTED).aggregate(t=Sum("amount"))["t"] or ZERO
    return render(request, "accounting/expense_list.html", {
        "page_obj": Paginator(expenses, 30).get_page(request.GET.get("page")),
        "form": form, "can_record": can_record, "total": total, "date_from": date_from, "date_to": date_to,
        "query": query, "account_id": account_id,
        "expense_accounts": Account.objects.filter(type=Account.Type.EXPENSE),
        "open_form": request.method == "POST",
    })


@any_permission(Permission.FIN_REPORTS_VIEW, Permission.EXPENSES_RECORD)
def expense_detail(request, pk):
    expense = get_object_or_404(Expense.objects.select_related("account", "drawer_cashier"), pk=pk)
    entries = JournalEntry.objects.filter(
        Q(source_type=JournalEntry.SourceType.EXPENSE, source_id=expense.pk)
        | Q(reversal_of__source_type=JournalEntry.SourceType.EXPENSE, reversal_of__source_id=expense.pk)
    ).order_by("id")
    return render(request, "accounting/expense_detail.html", {
        "expense": expense, "entries": entries, "void_form": VoidForm(),
        "can_record": _can(request, Permission.EXPENSES_RECORD),
    })


@any_permission(Permission.EXPENSES_RECORD)
def expense_void(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    if request.method == "POST":
        form = VoidForm(request.POST)
        if form.is_valid():
            try:
                services.void_expense(expense, request.user, form.cleaned_data["reason"])
                messages.success(request, "Expense voided; a reversing entry was posted.")
            except AccountingError as exc:
                _error(request, exc)
        else:
            messages.error(request, "Enter the reason for voiding the expense.")
    return redirect("accounting:expense_detail", pk=pk)


# ---------------------------------------------------------------- payables


@any_permission(Permission.FIN_REPORTS_VIEW, Permission.PAYABLES_MANAGE)
def bill_list(request):
    can_manage = _can(request, Permission.PAYABLES_MANAGE)
    form = BillForm(request.POST or None)
    if request.method == "POST":
        if not can_manage:
            raise PermissionDenied
        if form.is_valid():
            data = form.cleaned_data
            try:
                bill = services.create_bill(user=request.user, **data)
                messages.success(request, f"Bill from {bill.supplier.name} for ₱{bill.amount:,.2f} recorded.")
                return redirect("accounting:bill_detail", pk=bill.pk)
            except AccountingError as exc:
                _error(request, exc)
        else:
            _form_errors(request, form)
    bills = SupplierBill.objects.select_related("supplier")
    status = request.GET.get("status", "open")
    if status == "open":
        bills = bills.exclude(status=SupplierBill.Status.PAID)
    elif status in SupplierBill.Status.values:
        bills = bills.filter(status=status)
    else:
        status = "all"
    supplier_id = request.GET.get("supplier", "")
    if supplier_id.isdigit():
        bills = bills.filter(supplier_id=int(supplier_id))
    today = timezone.localdate()
    open_bills = SupplierBill.objects.exclude(status=SupplierBill.Status.PAID)
    totals = {
        "owed": sum((b.balance for b in open_bills), ZERO),
        "overdue": sum((b.balance for b in open_bills.filter(due_date__lt=today)), ZERO),
        "due_week": sum((b.balance for b in open_bills.filter(due_date__gte=today, due_date__lte=today + datetime.timedelta(days=7))), ZERO),
    }
    return render(request, "accounting/bill_list.html", {
        "page_obj": Paginator(bills.order_by("due_date", "id"), 30).get_page(request.GET.get("page")),
        "form": form, "can_manage": can_manage, "status": status, "supplier_id": supplier_id,
        "suppliers": Supplier.objects.filter(bills__isnull=False).distinct().order_by("name"),
        "totals": totals, "today": today, "open_form": request.method == "POST",
    })


@any_permission(Permission.FIN_REPORTS_VIEW, Permission.PAYABLES_MANAGE)
def bill_detail(request, pk):
    bill = get_object_or_404(SupplierBill.objects.select_related("supplier", "debit_account"), pk=pk)
    can_manage = _can(request, Permission.PAYABLES_MANAGE)
    form = BillPaymentForm(request.POST or None, initial={"amount": bill.balance})
    if request.method == "POST":
        if not can_manage:
            raise PermissionDenied
        if form.is_valid():
            try:
                payment = services.pay_bill(bill=bill, user=request.user, **form.cleaned_data)
                messages.success(request, f"Payment of ₱{payment.amount:,.2f} recorded.")
                return redirect("accounting:bill_detail", pk=pk)
            except AccountingError as exc:
                _error(request, exc)
        else:
            _form_errors(request, form)
    return render(request, "accounting/bill_detail.html", {
        "bill": bill, "payments": bill.payments.all(), "batches": bill.batches.select_related("product"),
        "form": form, "can_manage": can_manage, "today": timezone.localdate(),
        "open_form": request.method == "POST",
    })


# ---------------------------------------------------------------- cash closing


@any_permission(Permission.CASH_CLOSING_OWN, Permission.CASH_CLOSING_ALL, Permission.FIN_REPORTS_VIEW)
def cash_closing(request):
    can_all = _can(request, Permission.CASH_CLOSING_ALL)
    can_own = _can(request, Permission.CASH_CLOSING_OWN)
    see_all = can_all or _can(request, Permission.FIN_REPORTS_VIEW)
    today = timezone.localdate()

    cashiers = User.objects.filter(Q(role=User.Roles.CASHIER) | Q(sales__isnull=False)).distinct().order_by("first_name", "username")
    source = request.POST if request.method == "POST" else request.GET
    cashier = request.user
    if can_all and source.get("cashier", "").isdigit():
        cashier = get_object_or_404(User, pk=int(source["cashier"]))
    elif not can_own:
        cashier = None
    date = parse_date(source.get("date", "") or "") or today

    if request.method == "POST":
        if cashier is None or not (can_all or (can_own and cashier == request.user)):
            raise PermissionDenied
        counts = {key: request.POST.get(key, "") for key, _, _ in DENOMINATIONS}
        try:
            closing = services.close_cash_drawer(
                cashier=cashier, date=date, counts=counts, user=request.user, notes=request.POST.get("notes", ""),
            )
            messages.success(
                request,
                f"Drawer closed: counted ₱{closing.counted_cash:,.2f}, expected ₱{closing.expected_cash:,.2f} "
                f"({closing.status_label.lower()}{'' if not closing.difference else f' ₱{abs(closing.difference):,.2f}'}).",
            )
            return redirect("accounting:cash_closing_detail", pk=closing.pk)
        except (AccountingError, ValueError) as exc:
            _error(request, exc)

    existing = CashClosing.objects.filter(cashier=cashier, date=date).first() if cashier else None
    history = CashClosing.objects.all() if see_all else CashClosing.objects.filter(cashier=request.user)
    return render(request, "accounting/cash_closing.html", {
        "cashier": cashier,
        "date": date,
        "today": today,
        "summary": services.drawer_summary(cashier, date) if cashier and not existing else None,
        "existing": existing,
        "can_close": cashier is not None and (can_all or (can_own and cashier == request.user)) and date <= today,
        "can_all": can_all,
        "cashiers": cashiers,
        "denominations": [(key, label, value) for key, label, value in DENOMINATIONS],
        "history": history.select_related("cashier")[:15],
        "posted_counts": {key: request.POST.get(key, "") for key, _, _ in DENOMINATIONS} if request.method == "POST" else {},
    })


@any_permission(Permission.CASH_CLOSING_OWN, Permission.CASH_CLOSING_ALL, Permission.FIN_REPORTS_VIEW)
def cash_closing_detail(request, pk):
    closing = get_object_or_404(CashClosing, pk=pk)
    if not (_can(request, Permission.CASH_CLOSING_ALL) or _can(request, Permission.FIN_REPORTS_VIEW)
            or closing.cashier_id == request.user.pk):
        raise PermissionDenied
    counts = [
        (label, value, closing.denominations.get(key, 0), value * closing.denominations.get(key, 0))
        for key, label, value in DENOMINATIONS
    ]
    return render(request, "accounting/cash_closing_detail.html", {
        "closing": closing,
        "counts": counts,
        "entry": services.existing_entry(JournalEntry.SourceType.CASH_CLOSING, closing.pk, "over_short"),
        "summary": services.drawer_summary(closing.cashier, closing.date),
    })


# ---------------------------------------------------------------- periods


@any_permission(Permission.FIN_REPORTS_VIEW, Permission.ACCOUNTING_SETUP)
def period_list(request):
    today = timezone.localdate()
    # Make sure the last 12 months have a period row.
    year, month = today.year, today.month
    for _ in range(12):
        services.period_for(datetime.date(year, month, 1))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    periods = list(AccountingPeriod.objects.prefetch_related("reopen_logs")[:24])
    for period in periods:
        period.entry_count = JournalEntry.objects.filter(date__gte=period.start_date, date__lte=period.end_date).count()
        period.can_close = not period.is_closed and period.end_date < today
    return render(request, "accounting/period_list.html", {
        "periods": periods,
        "can_setup": _can(request, Permission.ACCOUNTING_SETUP),
        "can_reopen": has_full_access(request.user),
        "reopen_form": ReopenPeriodForm(),
    })


@any_permission(Permission.ACCOUNTING_SETUP)
def period_close(request, pk):
    period = get_object_or_404(AccountingPeriod, pk=pk)
    if request.method == "POST":
        try:
            services.close_period(period, request.user)
            messages.success(request, f"{period} closed. Nothing can be posted in it now.")
        except AccountingError as exc:
            _error(request, exc)
    return redirect("accounting:period_list")


@login_required
def period_reopen(request, pk):
    if not has_full_access(request.user):
        messages.error(request, "Only an Administrator can reopen a closed period.")
        raise PermissionDenied
    period = get_object_or_404(AccountingPeriod, pk=pk)
    if request.method == "POST":
        try:
            services.reopen_period(period, request.user, request.POST.get("reason", ""))
            messages.success(request, f"{period} reopened. The reason was logged.")
        except AccountingError as exc:
            _error(request, exc)
    return redirect("accounting:period_list")


# ---------------------------------------------------------------- reports

REPORTS = [
    ("report_trial_balance", "Trial Balance", "bi-list-check", "Every account's balance; debits must equal credits."),
    ("report_income_statement", "Income Statement", "bi-graph-up-arrow", "Net sales, gross profit, expenses and net income."),
    ("report_balance_sheet", "Balance Sheet", "bi-bank", "Assets, liabilities and equity on a date."),
    ("report_general_ledger", "General Ledger", "bi-journal-text", "Every posting to one account, with running balance."),
    ("report_daily_sales", "Daily Sales Summary", "bi-calendar3", "Sales per day by payment method."),
    ("report_customer_credit", "Customer Credit", "bi-person-vcard", "Every customer's credit limit, what they owe and credit remaining."),
    ("report_ar_aging", "Receivables Aging", "bi-people", "What customers owe on store credit, by age."),
    ("report_ap_aging", "Payables Aging", "bi-truck", "What the store owes suppliers, by days past due."),
    ("report_expense_summary", "Expense Summary", "bi-receipt", "Expenses by account and month."),
    ("report_cash_closings", "Cash Closing History", "bi-safe", "Drawer counts with over/short totals."),
]


@any_permission(Permission.FIN_REPORTS_VIEW)
def reports_index(request):
    today = timezone.localdate()
    try:
        mtd = reports.month_to_date(today)
        tb = reports.trial_balance(None, today)
    except AccountingError as exc:
        _error(request, exc)
        mtd, tb = None, None
    return render(request, "accounting/reports/index.html", {"reports": REPORTS, "mtd": mtd, "tb": tb})


def _render_report(request, template, report, extra=None):
    exported = export_response(report, request.GET.get("export", ""))
    if exported is not None:
        return exported
    printing = request.GET.get("print") == "1"
    query = request.GET.copy()
    for key in ("print", "export", "page"):
        query.pop(key, None)
    context = {
        "report": report,
        "base_template": "accounting/print_base.html" if printing else "base/base.html",
        "printing": printing,
        "query": query.urlencode(),
        **(extra or {}),
    }
    return render(request, template, context)


def _report(request, builder, template, *, as_of=False, extra=None):
    date_from, date_to = _date_range(request)
    try:
        report = builder(date_to) if as_of else builder(date_from, date_to)
    except AccountingError as exc:
        _error(request, exc)
        return redirect("accounting:reports")
    return _render_report(request, template, report, {
        "date_from": None if as_of else date_from, "date_to": date_to, "as_of": as_of, **(extra or {}),
    })


@any_permission(Permission.FIN_REPORTS_VIEW)
def report_trial_balance(request):
    return _report(request, reports.trial_balance, "accounting/reports/trial_balance.html")


@any_permission(Permission.FIN_REPORTS_VIEW)
def report_income_statement(request):
    return _report(request, reports.income_statement, "accounting/reports/income_statement.html")


@any_permission(Permission.FIN_REPORTS_VIEW)
def report_balance_sheet(request):
    return _report(request, reports.balance_sheet, "accounting/reports/balance_sheet.html", as_of=True)


@any_permission(Permission.FIN_REPORTS_VIEW)
def report_general_ledger(request):
    accounts = Account.objects.all()
    account_id = request.GET.get("account", "")
    account = accounts.filter(pk=int(account_id)).first() if account_id.isdigit() else None
    if account is None:
        try:
            account = AccountingSettings.load().cash_on_hand
        except AccountingError:
            account = accounts.first()
    if account is None:
        messages.error(request, "There are no accounts yet.")
        return redirect("accounting:reports")
    date_from, date_to = _date_range(request)
    report = reports.general_ledger(account, date_from, date_to)
    return _render_report(request, "accounting/reports/general_ledger.html", report, {
        "date_from": date_from, "date_to": date_to, "accounts": accounts, "account": account,
    })


@any_permission(Permission.FIN_REPORTS_VIEW)
def report_daily_sales(request):
    return _report(request, reports.daily_sales, "accounting/reports/daily_sales.html")


@any_permission(Permission.FIN_REPORTS_VIEW)
def report_customer_credit(request):
    show = request.GET.get("show", "credit")
    if show not in ("credit", "owing", "all"):
        show = "credit"
    query = request.GET.get("q", "").strip()
    return _render_report(request, "accounting/reports/customer_credit.html", reports.customer_credit(show, query), {
        "no_dates": True, "show": show, "search": query,
        "can_receive": _can(request, Permission.CREDIT_PAYMENTS),
        "can_edit_customer": _can(request, Permission.CUSTOMERS_MANAGE),
        "can_set_credit": _can(request, Permission.CUSTOMERS_CREDIT),
        "pending_requests": {
            r.customer_id: r for r in CreditLimitRequest.objects.filter(status=CreditLimitRequest.Status.PENDING)
        },
    })


@any_permission(Permission.FIN_REPORTS_VIEW)
def report_ar_aging(request):
    return _report(request, reports.ar_aging, "accounting/reports/ar_aging.html", as_of=True)


@any_permission(Permission.FIN_REPORTS_VIEW)
def report_ap_aging(request):
    return _report(request, reports.ap_aging, "accounting/reports/ap_aging.html", as_of=True)


@any_permission(Permission.FIN_REPORTS_VIEW)
def report_expense_summary(request):
    return _report(request, reports.expense_summary, "accounting/reports/expense_summary.html")


@any_permission(Permission.FIN_REPORTS_VIEW)
def report_cash_closings(request):
    return _report(request, reports.cash_closing_history, "accounting/reports/cash_closings.html")

