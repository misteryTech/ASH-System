from django.urls import path

from . import views

app_name = "accounting"

urlpatterns = [
    path("", views.index, name="index"),
    path("accounts/", views.account_list, name="account_list"),
    path("accounts/new/", views.account_form, name="account_create"),
    path("accounts/<int:pk>/edit/", views.account_form, name="account_edit"),
    path("settings/", views.settings_view, name="settings"),
    path("journal/", views.journal_list, name="journal_list"),
    path("journal/new/", views.journal_create, name="journal_create"),
    path("journal/opening-balances/", views.opening_balances, name="opening_balances"),
    path("journal/owner-and-transfers/", views.owner_transaction, name="owner_transaction"),
    path("journal/<int:pk>/", views.journal_detail, name="journal_detail"),
    path("journal/<int:pk>/edit/", views.journal_create, name="journal_edit"),
    path("journal/<int:pk>/post/", views.journal_post, name="journal_post"),
    path("journal/<int:pk>/delete/", views.journal_delete, name="journal_delete"),
    path("journal/<int:pk>/reverse/", views.journal_reverse, name="journal_reverse"),
    path("expenses/", views.expense_list, name="expense_list"),
    path("expenses/<int:pk>/", views.expense_detail, name="expense_detail"),
    path("expenses/<int:pk>/void/", views.expense_void, name="expense_void"),
    path("payables/", views.bill_list, name="bill_list"),
    path("payables/<int:pk>/", views.bill_detail, name="bill_detail"),
    path("cash-closing/", views.cash_closing, name="cash_closing"),
    path("cash-closing/<int:pk>/", views.cash_closing_detail, name="cash_closing_detail"),
    path("periods/", views.period_list, name="period_list"),
    path("periods/<int:pk>/close/", views.period_close, name="period_close"),
    path("periods/<int:pk>/reopen/", views.period_reopen, name="period_reopen"),
    path("reports/", views.reports_index, name="reports"),
    path("reports/trial-balance/", views.report_trial_balance, name="report_trial_balance"),
    path("reports/income-statement/", views.report_income_statement, name="report_income_statement"),
    path("reports/balance-sheet/", views.report_balance_sheet, name="report_balance_sheet"),
    path("reports/general-ledger/", views.report_general_ledger, name="report_general_ledger"),
    path("reports/daily-sales/", views.report_daily_sales, name="report_daily_sales"),
    path("reports/customer-credit/", views.report_customer_credit, name="report_customer_credit"),
    path("reports/receivables-aging/", views.report_ar_aging, name="report_ar_aging"),
    path("reports/payables-aging/", views.report_ap_aging, name="report_ap_aging"),
    path("reports/expenses/", views.report_expense_summary, name="report_expense_summary"),
    path("reports/cash-closings/", views.report_cash_closings, name="report_cash_closings"),
]
