from django import forms

from apps.inventory.validators import validate_image_file

from .models import CreditPayment, Customer

INPUT = {"class": "form-control"}


class CustomerForm(forms.ModelForm):
    """Register / edit a customer. The VIP fields are only on the form for
    users allowed to set VIP discounts (can_set_vip=True), the credit limit
    only for users allowed to give store credit (can_set_credit=True)."""

    remove_id_photo = forms.BooleanField(
        required=False, label="Remove the ID photo", widget=forms.CheckboxInput(attrs={"class": "form-check-input"})
    )

    class Meta:
        model = Customer
        fields = [
            "name", "phone", "email", "address", "notes",
            "id_type", "id_number", "id_photo",
            "is_vip", "discount_percent", "credit_limit", "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs=INPUT),
            "phone": forms.TextInput(attrs={**INPUT, "inputmode": "tel"}),
            "email": forms.EmailInput(attrs=INPUT),
            "address": forms.Textarea(attrs={**INPUT, "rows": 2}),
            "notes": forms.Textarea(attrs={**INPUT, "rows": 2}),
            "is_vip": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "discount_percent": forms.NumberInput(attrs={**INPUT, "min": 0, "max": 100, "step": "0.01"}),
            "id_type": forms.Select(attrs={"class": "form-select"}),
            "id_number": forms.TextInput(attrs={**INPUT, "autocomplete": "off"}),
            "id_photo": forms.FileInput(attrs={**INPUT, "accept": "image/*"}),
            "credit_limit": forms.NumberInput(attrs={**INPUT, "min": 0, "step": "0.01"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, can_set_vip=False, can_set_credit=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.can_set_vip = can_set_vip
        self.can_set_credit = can_set_credit
        self._old_photo = self.instance.id_photo.name if self.instance.id_photo else ""
        self.fields["id_type"].choices = [("", "— No ID on file —")] + list(Customer.IdType.choices)
        self.fields["credit_limit"].required = False
        if not can_set_vip:
            del self.fields["is_vip"]
            del self.fields["discount_percent"]
        if not can_set_credit:
            del self.fields["credit_limit"]
        if not self._old_photo:
            del self.fields["remove_id_photo"]

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        if not name:
            raise forms.ValidationError("Customer name is required.")
        return name

    def clean_phone(self):
        phone = self.cleaned_data.get("phone", "").strip()
        if phone and Customer.objects.filter(phone=phone).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Another customer already has this phone number.")
        return phone

    def clean_id_number(self):
        return " ".join(self.cleaned_data.get("id_number", "").split()).upper()

    def clean_id_photo(self):
        photo = self.cleaned_data.get("id_photo")
        if photo and photo.name != self._old_photo:
            validate_image_file(photo)
        return photo

    def clean_credit_limit(self):
        value = self.cleaned_data.get("credit_limit")
        return self.instance.credit_limit if value is None else value

    def clean(self):
        cleaned = super().clean()
        if self.can_set_vip and cleaned.get("is_vip") and not cleaned.get("discount_percent"):
            self.add_error("discount_percent", "Set the VIP discount (more than 0%).")
        id_type, id_number = cleaned.get("id_type"), cleaned.get("id_number")
        if id_type and not id_number:
            self.add_error("id_number", "Enter the ID number.")
        if id_number and not id_type:
            self.add_error("id_type", "Choose the type of ID.")
        if id_type and id_number and Customer.objects.filter(id_type=id_type, id_number=id_number).exclude(
            pk=self.instance.pk
        ).exists():
            self.add_error("id_number", "Another customer is already registered with this ID.")
        limit = cleaned.get("credit_limit")
        if self.can_set_credit and limit and limit > 0 and not (id_type and id_number):
            self.add_error("credit_limit", "Store credit needs the customer's ID on file — fill in the ID type and number.")
        return cleaned

    def save(self, commit=True):
        customer = super().save(commit=False)
        new_upload = "id_photo" in self.changed_data and self.cleaned_data.get("id_photo")
        if self.cleaned_data.get("remove_id_photo") and not new_upload:
            customer.id_photo = ""
        if commit:
            customer.save()
            if self._old_photo and customer.id_photo.name != self._old_photo:
                customer.id_photo.storage.delete(self._old_photo)
        return customer


class CreditPaymentForm(forms.Form):
    amount = forms.DecimalField(
        min_value=0.01, max_digits=12, decimal_places=2, label="Amount paid (₱)",
        widget=forms.NumberInput(attrs={**INPUT, "min": "0.01", "step": "0.01", "inputmode": "decimal"}),
    )
    method = forms.ChoiceField(
        choices=CreditPayment.Method.choices, label="Paid by",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    reference = forms.CharField(
        required=False, max_length=64, label="Reference no. (GCash / card)",
        widget=forms.TextInput(attrs={**INPUT, "autocomplete": "off"}),
    )
    notes = forms.CharField(required=False, max_length=200, widget=forms.TextInput(attrs=INPUT))
