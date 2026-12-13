"""Default chart of accounts and the account each automatic posting uses.

seed_chart() is used by the data migration and by
`python manage.py seed_chart_of_accounts`. It only adds what is missing:
running it again never changes or duplicates accounts the store already has.
"""

# (code, name, type, normal balance, description)
DEFAULT_ACCOUNTS = [
    ("1010", "Cash on Hand", "ASSET", "DEBIT", "Cash in the store and cashier drawers."),
    ("1020", "Cash in Bank", "ASSET", "DEBIT", ""),
    ("1030", "E-wallet Clearing (GCash/Maya)", "ASSET", "DEBIT", "E-wallet payments not yet moved to the bank."),
    ("1040", "Card Clearing", "ASSET", "DEBIT", "Card payments not yet settled by the bank."),
    ("1100", "Accounts Receivable – Store Credit", "ASSET", "DEBIT", "What customers owe on store credit."),
    ("1200", "Merchandise Inventory", "ASSET", "DEBIT", "Stock on hand at FIFO cost."),
    ("2010", "Accounts Payable – Suppliers", "LIABILITY", "CREDIT", ""),
    ("2100", "Output VAT Payable", "LIABILITY", "CREDIT", ""),
    ("3010", "Owner's Capital", "EQUITY", "CREDIT", ""),
    ("3020", "Owner's Drawings", "EQUITY", "DEBIT", "Contra-equity: money the owner takes out."),
    ("3100", "Retained Earnings", "EQUITY", "CREDIT", ""),
    ("4010", "Sales Revenue", "REVENUE", "CREDIT", ""),
    ("4020", "Sales Discounts", "REVENUE", "DEBIT", "Contra-revenue: manual and VIP discounts."),
    ("4040", "Sales Returns", "REVENUE", "DEBIT", "Contra-revenue: goods customers returned or exchanged."),
    ("4030", "Cash Over/Short Income", "REVENUE", "CREDIT", "Cash counted above what was expected."),
    ("5010", "Cost of Goods Sold", "EXPENSE", "DEBIT", "FIFO cost of the units sold."),
    ("5020", "Inventory Loss/Damage", "EXPENSE", "DEBIT", "Damaged, expired or lost stock."),
    ("6010", "Rent", "EXPENSE", "DEBIT", ""),
    ("6020", "Utilities", "EXPENSE", "DEBIT", ""),
    ("6030", "Salaries & Wages", "EXPENSE", "DEBIT", ""),
    ("6040", "Supplies", "EXPENSE", "DEBIT", ""),
    ("6050", "Transportation", "EXPENSE", "DEBIT", ""),
    ("6060", "Repairs & Maintenance", "EXPENSE", "DEBIT", ""),
    ("6070", "Cash Short Expense", "EXPENSE", "DEBIT", "Cash counted below what was expected."),
    ("6090", "Miscellaneous Expense", "EXPENSE", "DEBIT", ""),
]

# AccountingSettings field -> default account code. Every account named here
# is a system account.
DEFAULT_MAPPING = {
    "cash_on_hand": "1010",
    "cash_in_bank": "1020",
    "ewallet_clearing": "1030",
    "card_clearing": "1040",
    "receivable_credit": "1100",
    "inventory": "1200",
    "payable": "2010",
    "output_vat": "2100",
    "owner_capital": "3010",
    "owner_drawings": "3020",
    "retained_earnings": "3100",
    "sales_revenue": "4010",
    "sales_discounts": "4020",
    "cash_over": "4030",
    "cost_of_goods_sold": "5010",
    "inventory_loss": "5020",
    "cash_short": "6070",
    "sales_returns": "4040",
}


def seed_chart(Account, AccountingSettings):
    """Create missing default accounts and the settings row. Takes the model
    classes so the data migration can pass its historical models.
    Returns (accounts created, settings created)."""
    system_codes = set(DEFAULT_MAPPING.values())
    created = 0
    by_code = {}
    for code, name, type_, balance, description in DEFAULT_ACCOUNTS:
        account, was_created = Account.objects.get_or_create(
            code=code,
            defaults={
                "name": name, "type": type_, "normal_balance": balance, "description": description,
                "is_system": code in system_codes,
            },
        )
        if not was_created and code in system_codes and not account.is_system:
            account.is_system = True
            account.save(update_fields=["is_system"])
        created += was_created
        by_code[code] = account

    # Older migrations pass a settings model without the newer fields.
    fields = {f.name for f in AccountingSettings._meta.get_fields()}
    mapping = {field: by_code[code] for field, code in DEFAULT_MAPPING.items() if field in fields}
    settings_created = False
    existing = AccountingSettings.objects.filter(pk=1).first()
    if existing is None:
        AccountingSettings.objects.create(pk=1, **mapping)
        settings_created = True
    else:
        # Fill mapping fields added after the store was set up.
        blank = [field for field in mapping if getattr(existing, f"{field}_id") is None]
        for field in blank:
            setattr(existing, field, mapping[field])
        if blank:
            existing.save(update_fields=blank)
    return created, settings_created
