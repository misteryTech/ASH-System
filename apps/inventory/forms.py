import datetime

from django import forms
from django.forms import inlineformset_factory

from apps.accounting.services import PaymentTerms

from .models import (
    OPTIONAL_PRODUCT_IMAGES,
    Brand,
    Category,
    Manufacturer,
    Product,
    ProductAttributeValue,
    StorageLocation,
    Supplier,
)
from .services import generate_sku
from .validators import validate_image_file

INPUT_CLASS = "form-control"
SELECT_CLASS = "form-select"


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "parent", "description", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "parent": forms.Select(attrs={"class": SELECT_CLASS}),
            "description": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 2}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["parent"].queryset = Category.objects.filter(parent__isnull=True)
        self.fields["parent"].required = False


class BrandForm(forms.ModelForm):
    class Meta:
        model = Brand
        fields = ["name", "description", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "description": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 2}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class LocationForm(forms.ModelForm):
    class Meta:
        model = StorageLocation
        fields = ["name", "area", "description", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "e.g. Shelf A-1"}),
            "area": forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "e.g. Front Store", "list": "location-areas"}),
            "description": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 2}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


def location_choices(current=None):
    """Active locations, plus the current one even if it was deactivated."""
    from django.db.models import Q

    query = Q(is_active=True)
    if current is not None:
        query |= Q(pk=current.pk)
    return StorageLocation.objects.filter(query)


class ManufacturerForm(forms.ModelForm):
    class Meta:
        model = Manufacturer
        fields = ["name", "country", "description", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "country": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "description": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 2}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


class SupplierForm(forms.ModelForm):
    class Meta:
        model = Supplier
        fields = [
            "name", "contact_person", "contact_number", "email", "address",
            "tax_information", "is_active",
        ]
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "contact_person": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "contact_number": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "email": forms.EmailInput(attrs={"class": INPUT_CLASS}),
            "address": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 2}),
            "tax_information": forms.TextInput(attrs={"class": INPUT_CLASS}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }


PRODUCT_FIELDS = [
    "sku", "barcode_number", "name", "short_description", "description",
    "category", "brand", "manufacturer", "made_by", "country_of_origin",
    "model_number", "part_number", "oem_number", "alternate_part_number",
    "supplier_part_number",
    "color", "material", "finish", "size", "length", "width", "height",
    "diameter", "thickness", "weight", "unit_of_measurement",
    "packaging_type", "quantity_per_package",
    "cost_price", "wholesale_price", "retail_price", "suggested_retail_price",
    "selling_price", "discounted_price", "minimum_selling_price",
    "reorder_level", "location", "is_active",
]

_TEXT_FIELDS = [
    "name", "short_description", "made_by", "country_of_origin", "model_number",
    "part_number", "oem_number", "alternate_part_number", "supplier_part_number",
    "color", "material", "finish", "size", "packaging_type",
]
_NUMBER_FIELDS = [
    "length", "width", "height", "diameter", "thickness", "weight",
    "quantity_per_package", "cost_price", "wholesale_price", "retail_price",
    "suggested_retail_price", "selling_price", "discounted_price",
    "minimum_selling_price", "reorder_level",
]

# Fields the model actually requires (blank=False). Listed explicitly here
# because Django is inconsistent about which of these get an HTML `required`
# attribute automatically (Select widgets in particular often don't), so we
# force it on every one of them for a consistent, strict client-side hint —
# the real enforcement is still server-side via full_clean().
REQUIRED_PRODUCT_FIELDS = [
    "name", "category", "unit_of_measurement", "cost_price", "selling_price", "reorder_level",
]


class ProductForm(forms.ModelForm):
    sku = forms.CharField(
        required=False,
        label="SKU",
        help_text="Leave blank to auto-generate from category and brand.",
        widget=forms.TextInput(attrs={"class": INPUT_CLASS}),
    )
    barcode_number = forms.CharField(
        required=False,
        label="Barcode Number",
        help_text="Leave blank to use the SKU as the barcode value.",
        widget=forms.TextInput(attrs={"class": INPUT_CLASS}),
    )
    confirm_duplicate = forms.BooleanField(required=False, widget=forms.HiddenInput)

    class Meta:
        model = Product
        fields = PRODUCT_FIELDS
        widgets = {
            "description": forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 3}),
            "category": forms.Select(attrs={"class": SELECT_CLASS}),
            "brand": forms.Select(attrs={"class": SELECT_CLASS}),
            "manufacturer": forms.Select(attrs={"class": SELECT_CLASS}),
            "unit_of_measurement": forms.Select(attrs={"class": SELECT_CLASS}),
            "location": forms.Select(attrs={"class": SELECT_CLASS, "data-location-select": "1"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name in _TEXT_FIELDS:
            self.fields[field_name].widget.attrs.setdefault("class", INPUT_CLASS)
        for field_name in _NUMBER_FIELDS:
            self.fields[field_name].widget.attrs.setdefault("class", INPUT_CLASS)
        for field_name in REQUIRED_PRODUCT_FIELDS:
            self.fields[field_name].widget.attrs["required"] = "required"
        self.fields["category"].queryset = Category.objects.filter(is_active=True)
        self.fields["brand"].queryset = Brand.objects.filter(is_active=True)
        self.fields["manufacturer"].queryset = Manufacturer.objects.filter(is_active=True)
        self.fields["location"].queryset = location_choices(self.instance.location if self.instance.pk else None)
        self.fields["location"].empty_label = "— Not set —"

    def clean(self):
        cleaned_data = super().clean()
        min_price = cleaned_data.get("minimum_selling_price")
        selling_price = cleaned_data.get("selling_price")
        if min_price is not None and selling_price is not None and min_price > selling_price:
            self.add_error("minimum_selling_price", "Minimum selling price cannot exceed the selling price.")

        # Generated here (not in the view) so the SKU is already non-blank by
        # the time ModelForm._post_clean() runs instance.full_clean() — doing
        # it after is_valid() would be too late and fail the model's blank check.
        if not cleaned_data.get("sku") and cleaned_data.get("category"):
            cleaned_data["sku"] = generate_sku(cleaned_data["category"], cleaned_data.get("brand"))

        return cleaned_data


class ProductImageForm(forms.Form):
    image = forms.ImageField(widget=forms.ClearableFileInput(attrs={"class": "form-control"}))
    is_primary = forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={"class": "form-check-input"}))

    def clean_image(self):
        image = self.cleaned_data["image"]
        validate_image_file(image)
        return image


def _image_field(label):
    return forms.ImageField(
        required=False,
        label=label,
        widget=forms.FileInput(attrs={"class": INPUT_CLASS, "accept": "image/*"}),
    )


def _remove_field():
    return forms.BooleanField(required=False, widget=forms.CheckboxInput(attrs={"class": "form-check-input"}))


class ProductImagesForm(forms.Form):
    """Fixed image slots on the product form: one main image + optional images.

    Uploading into a slot that already has an image replaces it; ticking the
    slot's remove box deletes it. Slot names: "main", "optional_1".."optional_N".
    """

    SLOT_NAMES = ["main"] + [f"optional_{i}" for i in range(1, OPTIONAL_PRODUCT_IMAGES + 1)]

    def __init__(self, *args, current_images=None, **kwargs):
        super().__init__(*args, **kwargs)
        # current_images: {slot_name: ProductImage or None}, used to show previews.
        self.current_images = current_images or {}
        for slot in self.SLOT_NAMES:
            label = "Main Image" if slot == "main" else f"Optional Image {slot.rsplit('_', 1)[1]}"
            self.fields[f"{slot}_image"] = _image_field(label)
            self.fields[f"{slot}_remove"] = _remove_field()

    def clean(self):
        cleaned_data = super().clean()
        for slot in self.SLOT_NAMES:
            upload = cleaned_data.get(f"{slot}_image")
            if upload:
                try:
                    validate_image_file(upload)
                except forms.ValidationError as exc:
                    self.add_error(f"{slot}_image", exc)
        return cleaned_data

    def slots(self):
        """Template helper: one entry per slot with its fields and current image."""
        return [
            {
                "name": slot,
                "is_main": slot == "main",
                "image_field": self[f"{slot}_image"],
                "remove_field": self[f"{slot}_remove"],
                "current": self.current_images.get(slot),
            }
            for slot in self.SLOT_NAMES
        ]


class StockAddForm(forms.Form):
    """Receive Stock: one delivery of one product, saved as one FIFO batch
    by stock_fifo.receive_stock()."""

    quantity = forms.IntegerField(
        min_value=1,
        label="Quantity Received",
        widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 1}),
    )
    unit_cost = forms.DecimalField(
        min_value=0,
        max_digits=12,
        decimal_places=2,
        label="Unit Cost (₱)",
        widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "step": "0.01"}),
        help_text="Defaults to the product's cost price.",
    )
    date_received = forms.DateField(
        label="Date Received",
        widget=forms.DateInput(attrs={"class": INPUT_CLASS, "type": "date"}),
        help_text="Defaults to today; can be backdated, but not set in the future.",
    )
    supplier = forms.ModelChoiceField(
        queryset=Supplier.objects.filter(is_active=True),
        required=False,
        empty_label="— No supplier —",
        widget=forms.Select(attrs={"class": SELECT_CLASS}),
    )
    invoice_number = forms.CharField(
        required=False,
        max_length=100,
        label="Invoice/DR Number",
        widget=forms.TextInput(attrs={"class": INPUT_CLASS}),
    )
    location = forms.ModelChoiceField(
        queryset=StorageLocation.objects.none(),
        required=False,
        label="Put away at (location)",
        empty_label="— Not set —",
        widget=forms.Select(attrs={"class": SELECT_CLASS, "data-location-select": "1"}),
    )
    set_product_location = forms.BooleanField(
        required=False,
        label="Also make this the product's usual location",
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    expiry_date = forms.DateField(
        required=False,
        label="Expiry Date",
        widget=forms.DateInput(attrs={"class": INPUT_CLASS, "type": "date"}),
    )
    remarks = forms.CharField(
        required=False,
        label="Remarks",
        widget=forms.Textarea(attrs={"class": INPUT_CLASS, "rows": 2}),
    )
    payment_terms = forms.ChoiceField(
        label="Payment terms",
        choices=PaymentTerms.CHOICES,
        initial=PaymentTerms.PAID,
        required=False,
        widget=forms.Select(attrs={"class": SELECT_CLASS, "data-payment-terms": "1"}),
        help_text="Paid now: the books take it from Cash on Hand. On account: it goes on the supplier's bill.",
    )
    due_date = forms.DateField(
        required=False,
        label="Bill due date",
        widget=forms.DateInput(attrs={"class": INPUT_CLASS, "type": "date"}),
        help_text="For stock on account. Defaults to 30 days after the date received.",
    )

    def __init__(self, *args, product=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.product = product
        current = product.location if product is not None else None
        self.fields["location"].queryset = location_choices(current)
        if product is not None and not self.is_bound:
            # Defaults to where the item is usually kept; with no usual
            # location yet, this delivery's location becomes it.
            self.initial.setdefault("location", product.location_id)
            self.initial.setdefault("set_product_location", product.location_id is None)

    def clean_date_received(self):
        value = self.cleaned_data["date_received"]
        if value > datetime.date.today():
            raise forms.ValidationError("Date received cannot be in the future.")
        return value

    def clean_payment_terms(self):
        return self.cleaned_data.get("payment_terms") or PaymentTerms.PAID

    def clean(self):
        from .stock_fifo import margin_error

        cleaned_data = super().clean()
        received = cleaned_data.get("date_received")
        expiry = cleaned_data.get("expiry_date")
        if received and expiry and expiry < received:
            self.add_error("expiry_date", "Expiry date cannot be before the date received.")
        if cleaned_data.get("payment_terms") == PaymentTerms.ON_ACCOUNT:
            if not cleaned_data.get("supplier"):
                self.add_error("supplier", "Choose the supplier for stock received on account.")
            due = cleaned_data.get("due_date")
            if received and due and due < received:
                self.add_error("due_date", "The bill due date cannot be before the date received.")
        if self.product is not None:
            error = margin_error(self.product.selling_price, cleaned_data.get("unit_cost"))
            if error:
                self.add_error("unit_cost", error)
        return cleaned_data


ProductAttributeValueFormSet = inlineformset_factory(
    Product,
    ProductAttributeValue,
    fields=["attribute", "value"],
    widgets={
        "attribute": forms.Select(attrs={"class": SELECT_CLASS}),
        "value": forms.TextInput(attrs={"class": INPUT_CLASS}),
    },
    extra=6,
    can_delete=True,
)
