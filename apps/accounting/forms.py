import datetime

from django import forms
from django.utils import timezone

from apps.accounts.models import User
from apps.inventory.models import Supplier
from apps.inventory.validators import validate_image_file

from .models import Account, AccountingSettings, Expense, PaidFrom
from .services import OwnerTransaction

INPUT = {"class": "form-control"}
SELECT = {"class": "form-select"}
CHECK = {"class": "form-check-input"}
MONEY = {**INPUT, "min": "0.01", "step": "0.01", "inputmode": "decimal"}


def date_input():
    return forms.DateInput(attrs={**INPUT, "type": "date"})


def not_future(value):
    if value and value > timezone.localdate():
        raise forms.ValidationError("The date cannot be in the future.")
    return value


class AccountForm(forms.ModelForm):
    class Meta:
        model = Account
        fields = ["code", "name", "type", "normal_balance", "parent", "description", "is_active"]
        widgets = {
            "code": forms.TextInput(attrs=INPUT),
            "name": forms.TextInput(attrs=INPUT),
            "type": forms.Select(attrs=SELECT),
            "normal_balance": forms.Select(attrs=SELECT),
            "parent": forms.Select(attrs=SELECT),
            "description": forms.TextInput(attrs=INPUT),
            "is_active": forms.CheckboxInput(attrs=CHECK),
        }
        help_texts = {
            "normal_balance": "Debit for assets and expenses, credit for liabilities, equity and revenue — "
            "the opposite for a contra account (e.g. Sales Discounts).",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["normal_balance"].required = False
        parents = Account.objects.filter(is_active=True)
        if self.instance.pk:
            parents = parents.exclude(pk=self.instance.pk)
        self.fields["parent"].queryset = parents
        self.fields["parent"].required = False
        if self.instance.pk and self.instance.is_system:
            for name in ("type", "normal_balance"):
                self.fields[name].disabled = True
                self.fields[name].help_text = "System account: used by automatic postings, so this cannot change."

    def clean_code(self):
        code = self.cleaned_data["code"].strip()
        if not code.isdigit():
            raise forms.ValidationError("Use numbers only, e.g. 6100.")
        return code

    def clean(self):
        data = super().clean()
        if data.get("type") and not data.get("normal_balance"):
            data["normal_balance"] = Account.NATURAL_BALANCE[data["type"]]
        if self.instance.pk and "is_active" in self.changed_data and not data.get("is_active"):
            settings_obj = AccountingSettings.objects.filter(pk=1).first()
            if settings_obj and any(getattr(settings_obj, f"{f}_id") == self.instance.pk for f in AccountingSettings.MAPPING_FIELDS):
                self.add_error("is_active", "This account is used by an automatic posting. Change the mapping first.")
        return data


class AccountingSettingsForm(forms.ModelForm):
    class Meta:
        model = AccountingSettings
        fields = AccountingSettings.MAPPING_FIELDS + [
            "vat_registered", "vat_rate", "cash_over_short_alert", "bill_due_alert_days",
        ]
        widgets = {
            **{name: forms.Select(attrs=SELECT) for name in AccountingSettings.MAPPING_FIELDS},
            "vat_registered": forms.CheckboxInput(attrs=CHECK),
            "vat_rate": forms.NumberInput(attrs={**INPUT, "min": 0, "max": 100, "step": "0.01"}),
            "cash_over_short_alert": forms.NumberInput(attrs={**INPUT, "min": 0, "step": "0.01"}),
            "bill_due_alert_days": forms.NumberInput(attrs={**INPUT, "min": 0}),
        }

    # Expected account type for each mapping.
    EXPECTED = {
        "cash_on_hand": "ASSET", "cash_in_bank": "ASSET", "ewallet_clearing": "ASSET", "card_clearing": "ASSET",
        "receivable_credit": "ASSET", "inventory": "ASSET", "payable": "LIABILITY", "output_vat": "LIABILITY",
        "owner_capital": "EQUITY", "owner_drawings": "EQUITY", "retained_earnings": "EQUITY",
        "sales_revenue": "REVENUE", "sales_discounts": "REVENUE", "cash_over": "REVENUE",
        "cost_of_goods_sold": "EXPENSE", "inventory_loss": "EXPENSE", "cash_short": "EXPENSE",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, type_ in self.EXPECTED.items():
            self.fields[name].queryset = Account.objects.filter(type=type_, is_active=True)


class ExpenseForm(forms.ModelForm):
    class Meta:
        model = Expense
        fields = ["date", "account", "amount", "paid_from", "drawer_cashier", "payee", "reference", "receipt_photo", "remarks"]
        widgets = {
            "date": date_input(),
            "account": forms.Select(attrs=SELECT),
            "amount": forms.NumberInput(attrs=MONEY),
            "paid_from": forms.Select(attrs=SELECT),
            "drawer_cashier": forms.Select(attrs=SELECT),
            "payee": forms.TextInput(attrs=INPUT),
            "reference": forms.TextInput(attrs=INPUT),
            "receipt_photo": forms.FileInput(attrs={**INPUT, "accept": "image/*"}),
            "remarks": forms.Textarea(attrs={**INPUT, "rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["account"].queryset = Account.objects.filter(type=Account.Type.EXPENSE, is_active=True)
        self.fields["drawer_cashier"].queryset = User.objects.filter(is_active=True, role=User.Roles.CASHIER).order_by("first_name", "username")
        self.fields["drawer_cashier"].required = False
        self.fields["drawer_cashier"].empty_label = "— Not from a cashier's drawer —"
        self.fields["drawer_cashier"].help_text = "Cash paid out of a cashier's drawer lowers that day's expected cash."
        self.fields["receipt_photo"].validators.append(validate_image_file)
        self.initial.setdefault("date", timezone.localdate())

    def clean_date(self):
        return not_future(self.cleaned_data["date"])


class VoidForm(forms.Form):
    reason = forms.CharField(max_length=200, widget=forms.TextInput(attrs={**INPUT, "placeholder": "Reason for voiding"}))


class BillForm(forms.Form):
    supplier = forms.ModelChoiceField(queryset=Supplier.objects.filter(is_active=True), widget=forms.Select(attrs=SELECT))
    bill_number = forms.CharField(label="Supplier invoice / DR no.", max_length=100, required=False, widget=forms.TextInput(attrs=INPUT))
    bill_date = forms.DateField(widget=date_input())
    due_date = forms.DateField(widget=date_input())
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0.01, widget=forms.NumberInput(attrs=MONEY))
    debit_account = forms.ModelChoiceField(
        label="What is the bill for?", queryset=Account.objects.none(), widget=forms.Select(attrs=SELECT),
        help_text="Merchandise Inventory for goods; an expense account for services.",
    )
    notes = forms.CharField(max_length=255, required=False, widget=forms.TextInput(attrs=INPUT))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["debit_account"].queryset = Account.objects.filter(
            is_active=True, type__in=[Account.Type.ASSET, Account.Type.EXPENSE]
        )
        today = timezone.localdate()
        self.initial.setdefault("bill_date", today)
        self.initial.setdefault("due_date", today + datetime.timedelta(days=30))

    def clean_bill_date(self):
        return not_future(self.cleaned_data["bill_date"])


class BillPaymentForm(forms.Form):
    date = forms.DateField(widget=date_input())
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0.01, widget=forms.NumberInput(attrs=MONEY))
    paid_from = forms.ChoiceField(choices=PaidFrom.choices, widget=forms.Select(attrs=SELECT))
    reference = forms.CharField(label="Check / reference no.", max_length=64, required=False, widget=forms.TextInput(attrs=INPUT))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault("date", timezone.localdate())

    def clean_date(self):
        return not_future(self.cleaned_data["date"])


class OwnerTransactionForm(forms.Form):
    kind = forms.ChoiceField(choices=OwnerTransaction.CHOICES, widget=forms.Select(attrs=SELECT))
    date = forms.DateField(widget=date_input())
    amount = forms.DecimalField(max_digits=14, decimal_places=2, min_value=0.01, widget=forms.NumberInput(attrs=MONEY))
    fund = forms.ChoiceField(label="Cash / bank account", choices=OwnerTransaction.FUNDS, widget=forms.Select(attrs=SELECT),
                             help_text="For a transfer: where the money comes from.")
    to_fund = forms.ChoiceField(label="Transfer to", choices=OwnerTransaction.FUNDS, required=False,
                                widget=forms.Select(attrs=SELECT))
    description = forms.CharField(max_length=255, required=False, widget=forms.TextInput(attrs=INPUT))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.initial.setdefault("date", timezone.localdate())
        self.initial.setdefault("to_fund", "cash_in_bank")

    def clean_date(self):
        return not_future(self.cleaned_data["date"])


class ReopenPeriodForm(forms.Form):
    reason = forms.CharField(widget=forms.Textarea(attrs={**INPUT, "rows": 2}), max_length=1000)
