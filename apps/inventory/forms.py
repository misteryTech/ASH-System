import datetime

from django import forms
from django.db.models import Q
from django.forms import BaseFormSet, formset_factory

from apps.accounting.services import PaymentTerms

from .models import (
    OPTIONAL_PRODUCT_IMAGES,
    Brand,
    Category,
    Manufacturer,
    Product,
    StorageLocation,
    Supplier,
)
from .services import find_registered, generate_sku, variation_key, variation_labels
from .validators import normalize_name, validate_image_file

INPUT_CLASS = "form-control"
SELECT_CLASS = "form-select"


def variation_name_for(data):
    """What was typed, or else the country or manufacturer that makes the difference."""
    manufacturer = data.get("manufacturer")
    return data.get("variation") or data.get("country_of_origin") or (manufacturer.name[:100] if manufacturer else "")


VARIATION_NAME_REQUIRED = "Enter the variation, or its country or manufacturer."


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


# Lookups that can be added from a "+ New" window without leaving the page.
QUICK_ADD_FORMS = {
    "category": CategoryForm,
    "brand": BrandForm,
    "manufacturer": ManufacturerForm,
    "supplier": SupplierForm,
}


PRODUCT_FIELDS = [
    "sku", "barcode_number", "name", "short_description", "description",
    "category", "brand", "manufacturer", "made_by", "country_of_origin",
    "model_number", "part_number", "oem_number", "alternate_part_number",
    "supplier_part_number",
    "unit_of_measurement",
    "cost_price", "wholesale_price", "retail_price", "suggested_retail_price",
    "selling_price", "discounted_price", "minimum_selling_price",
    "reorder_level", "location", "is_active",
]

_TEXT_FIELDS = [
    "name", "short_description", "made_by", "country_of_origin", "model_number",
    "part_number", "oem_number", "alternate_part_number", "supplier_part_number",
]

# With variations, these belong to each variation (or are set later on its own
# page), so the shared part of the form ignores them.
PER_VARIATION_FIELDS = [
    "sku", "barcode_number", "model_number", "part_number", "oem_number",
    "alternate_part_number", "supplier_part_number",
    "cost_price", "wholesale_price", "retail_price", "suggested_retail_price",
    "selling_price", "discounted_price", "minimum_selling_price",
    "reorder_level", "location",
    "country_of_origin", "manufacturer", "unit_of_measurement",
]
SHARED_PRODUCT_FIELDS = [f for f in PRODUCT_FIELDS if f not in PER_VARIATION_FIELDS]

_NUMBER_FIELDS = [
    "cost_price", "wholesale_price", "retail_price",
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
        help_text="Leave blank to auto-generate. It will be the same as the SKU.",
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
            "manufacturer": forms.Select(attrs={"class": SELECT_CLASS, "data-lookup-select": "manufacturer"}),
            "unit_of_measurement": forms.Select(attrs={"class": SELECT_CLASS}),
            "location": forms.Select(attrs={"class": SELECT_CLASS, "data-location-select": "1"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }

    def __init__(self, *args, with_variations=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.with_variations = with_variations
        # Editing a variation: "name" is the main product's name, and the
        # variation has its own box. clean() joins them again.
        self.group = self.instance.variation_group if self.instance.pk else None
        if self.group:
            self.initial["name"] = self.group.name
            self.fields["variation_name"] = forms.CharField(
                required=False, max_length=100, initial=self.instance.variation_name, widget=forms.TextInput(attrs={"class": INPUT_CLASS})
            )
        if with_variations:
            if self.is_bound:
                self.data = self.data.copy()
                for field_name in PER_VARIATION_FIELDS:
                    self.data.pop(field_name, None)
            for field_name in PER_VARIATION_FIELDS:
                self.fields[field_name].required = False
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

    def _join_variation_name(self, cleaned_data):
        self.main_name = cleaned_data.get("name")
        name = variation_name_for({**cleaned_data, "variation": cleaned_data.get("variation_name")})
        if not name:
            self.add_error("variation_name", VARIATION_NAME_REQUIRED)
        if not self.main_name or not name:
            return
        edited = Product(
            variation_name=name, country_of_origin=cleaned_data.get("country_of_origin") or "",
            manufacturer=cleaned_data.get("manufacturer"),
        )
        siblings = list(self.group.live_products.exclude(pk=self.instance.pk).select_related("manufacturer"))
        if variation_key(edited) in {variation_key(s) for s in siblings}:
            self.add_error(
                "variation_name", "This product already has this variation with the same country and manufacturer."
            )
        labels = variation_labels([edited, *siblings])
        if max(len(Product.full_variation_name(self.main_name, label)) for label in labels) > 200:
            self.add_error("name", "This name is too long together with the variation names (200 characters at most).")
        cleaned_data["name"] = Product.full_variation_name(self.main_name, labels[0])
        self.instance.variation_name = name

    def clean(self):
        cleaned_data = super().clean()
        if self.group:
            self._join_variation_name(cleaned_data)
        min_price = cleaned_data.get("minimum_selling_price")
        selling_price = cleaned_data.get("selling_price")
        if min_price is not None and selling_price is not None and min_price > selling_price:
            self.add_error("minimum_selling_price", "Minimum selling price cannot exceed the selling price.")

        # Generated here (not in the view) so the SKU is already non-blank by
        # the time ModelForm._post_clean() runs instance.full_clean() — doing
        # it after is_valid() would be too late and fail the model's blank check.
        # Variations each get their own SKU when they are saved.
        if not self.with_variations and not cleaned_data.get("sku") and cleaned_data.get("category"):
            cleaned_data["sku"] = generate_sku(cleaned_data["category"], cleaned_data.get("brand"))

        return cleaned_data


class MainProductForm(forms.Form):
    """The details all variations of a main product share. Only what was
    changed is saved (shared_changes), so a detail that differs between the
    variations stays that way unless it is filled in."""

    SHARED = ("category", "brand", "made_by", "short_description", "description")
    DIFFERS = "Different per variation now. Leave blank to keep them, or fill in to use the same for all."

    def __init__(self, *args, group, variations, **kwargs):
        super().__init__(*args, **kwargs)
        self.group, self.variations = group, variations
        self.fields["name"] = forms.CharField(
            label="Main Product Name", max_length=200, initial=group.name, help_text="Changing this renames all its variations.",
        )
        self.fields.update(forms.fields_for_model(Product, self.SHARED, widgets={
            "description": forms.Textarea(attrs={"rows": 4}),
        }))
        for name in self.SHARED:
            field = self.fields[name]
            values = [getattr(v, name) for v in variations]
            if all(value == values[0] for value in values):
                field.initial = values[0]
            else:
                field.initial, field.required, field.help_text = None, False, self.DIFFERS
        for name, model in (("category", Category), ("brand", Brand)):
            used = [getattr(v, f"{name}_id") for v in variations]
            self.fields[name].queryset = model.objects.filter(Q(is_active=True) | Q(pk__in=[pk for pk in used if pk]))
        for field in self.fields.values():
            is_select = isinstance(field.widget, forms.Select)
            field.widget.attrs["class"] = SELECT_CLASS if is_select else INPUT_CLASS

    def shared_changes(self):
        return {name: self.cleaned_data[name] for name in self.changed_data if name in self.SHARED}

    def clean(self):
        data = super().clean()
        name = data.get("name")
        if not name or self.errors:
            return data
        if max(len(Product.full_variation_name(name, label)) for label in variation_labels(self.variations)) > 200:
            self.add_error("name", "This name is too long together with the variation names (200 characters at most).")
        elif {"name", "category", "brand"} & set(self.changed_data):
            first = self.variations[0]
            category = data["category"] if "category" in self.changed_data else first.category
            brand = data["brand"] if "brand" in self.changed_data else first.brand
            if find_registered(name, category, brand, exclude_group=self.group):
                self.add_error("name", "Another product is already registered with this name, category and brand.")
        return data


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

    MAIN_LABEL = "Main Image"
    SLOT_NAMES = ["main"] + [f"optional_{i}" for i in range(1, OPTIONAL_PRODUCT_IMAGES + 1)]

    def __init__(self, *args, current_images=None, **kwargs):
        super().__init__(*args, **kwargs)
        # current_images: {slot_name: ProductImage or None}, used to show previews.
        self.current_images = current_images or {}
        for slot in self.SLOT_NAMES:
            label = self.MAIN_LABEL if slot == "main" else f"Optional Image {slot.rsplit('_', 1)[1]}"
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


class VariationPhotoForm(ProductImagesForm):
    """The one photo of a variation; optional images belong to its main product."""

    MAIN_LABEL = "Variation Photo"
    SLOT_NAMES = ["main"]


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


class _RowForm(forms.Form):
    """One row of a table where rows are added and removed in the browser.
    Rows left completely blank are ignored."""

    ALWAYS_FILLED = ()  # fields with a default, which say nothing about the row

    def is_blank(self):
        return not any(
            str(self[name].value() or "").strip() for name in self.fields if name not in self.ALWAYS_FILLED
        )


class _RowFormSet(BaseFormSet):
    def filled(self):
        return [form for form in self.forms if not form.is_blank()]

    def visible_rows(self):
        """Rows to show: after a failed save, not the ones that were removed."""
        if not self.is_bound:
            return self.forms
        return self.filled() or self.forms[:1]

    def _reject_repeats(self, field, message):
        seen = set()
        for form in self.filled():
            key = normalize_name(form.cleaned_data.get(field) if hasattr(form, "cleaned_data") else "")
            if key and key in seen:
                form.add_error(field, message)
            seen.add(key)


class SpecificationForm(_RowForm):
    """The encoder types any attribute name; a new one is remembered and
    suggested next time (services.save_specifications)."""

    attribute = forms.CharField(
        required=False, max_length=100,
        widget=forms.TextInput(attrs={
            "class": INPUT_CLASS, "list": "spec-attributes", "placeholder": "e.g. Color", "aria-label": "Attribute",
            "autocomplete": "off",
        }),
    )
    value = forms.CharField(
        required=False, max_length=255,
        widget=forms.TextInput(attrs={"class": INPUT_CLASS, "placeholder": "e.g. Black", "aria-label": "Value"}),
    )

    def clean(self):
        data = super().clean()
        if data.get("attribute") and not data.get("value") and "value" not in self.errors:
            self.add_error("value", "Enter the value, or remove this row.")
        if data.get("value") and not data.get("attribute") and "attribute" not in self.errors:
            self.add_error("attribute", "Enter what this value is, e.g. Color.")
        return data


class BaseSpecificationFormSet(_RowFormSet):
    def clean(self):
        self._reject_repeats("attribute", "This attribute is already in the list.")

    def rows(self):
        return [(form.cleaned_data["attribute"], form.cleaned_data["value"]) for form in self.filled()]


SpecificationFormSet = formset_factory(SpecificationForm, formset=BaseSpecificationFormSet, extra=1)


def _price_input(label):
    return forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "step": "0.01", "aria-label": label})


def _text_input(label, placeholder=""):
    return forms.TextInput(attrs={"class": INPUT_CLASS, "aria-label": label, "placeholder": placeholder})


class VariationForm(_RowForm):
    """What differs between variations; everything else is shared."""

    ALWAYS_FILLED = ("unit_of_measurement",)
    # As shown: what it is on the first line, its prices and codes on the second.
    field_order = [
        "image", "variation", "country_of_origin", "manufacturer", "unit_of_measurement",
        "cost_price", "selling_price", "sku", "barcode_number", "part_number", "reorder_level", "location",
    ]

    image = forms.ImageField(
        required=False,
        widget=forms.FileInput(attrs={"class": "visually-hidden", "accept": "image/*", "aria-label": "Picture"}),
    )
    variation = forms.CharField(required=False, max_length=100, widget=forms.TextInput(attrs={
        "class": INPUT_CLASS, "aria-label": "Variation", "placeholder": "e.g. Red / Large",
        "list": "variation-names", "autocomplete": "off",
    }))
    country_of_origin = forms.CharField(
        required=False, max_length=100, widget=_text_input("Country of origin", "e.g. Japan")
    )
    manufacturer = forms.ModelChoiceField(
        queryset=Manufacturer.objects.filter(is_active=True), required=False, empty_label="— Not set —",
        widget=forms.Select(attrs={
            "class": SELECT_CLASS, "data-lookup-select": "manufacturer", "aria-label": "Manufacturer",
        }),
    )
    unit_of_measurement = forms.ChoiceField(
        label="Unit", choices=Product.UnitOfMeasurement.choices, initial=Product.UnitOfMeasurement.PIECE, required=False,
        widget=forms.Select(attrs={"class": SELECT_CLASS, "aria-label": "Unit"}),
    )
    sku = forms.CharField(label="SKU", required=False, max_length=64, widget=_text_input("SKU", "Auto"))
    barcode_number = forms.CharField(label="Barcode", required=False, max_length=64, widget=_text_input("Barcode", "Auto"))
    part_number = forms.CharField(required=False, max_length=100, widget=_text_input("Part number"))
    cost_price = forms.DecimalField(
        required=False, min_value=0, max_digits=12, decimal_places=2, widget=_price_input("Cost price")
    )
    selling_price = forms.DecimalField(
        required=False, min_value=0, max_digits=12, decimal_places=2, widget=_price_input("Selling price")
    )
    reorder_level = forms.IntegerField(
        required=False, min_value=0,
        widget=forms.NumberInput(attrs={"class": INPUT_CLASS, "min": 0, "aria-label": "Reorder level", "placeholder": "0"}),
    )
    location = forms.ModelChoiceField(
        queryset=StorageLocation.objects.filter(is_active=True), required=False, empty_label="— Not set —",
        widget=forms.Select(attrs={"class": SELECT_CLASS, "data-location-select": "1", "aria-label": "Location"}),
    )

    def clean_image(self):
        image = self.cleaned_data["image"]
        if image:
            validate_image_file(image)
        return image

    def clean(self):
        data = super().clean()
        if not self.is_blank():
            data["variation"] = variation_name_for(data)
            if not data["variation"] and not self.errors:
                self.add_error("variation", VARIATION_NAME_REQUIRED)
            for name in ("cost_price", "selling_price"):
                if data.get(name) in (None, "") and name not in self.errors:
                    self.add_error(name, "Required.")
        return data


class BaseVariationFormSet(_RowFormSet):
    def clean(self):
        if not self.filled():
            raise forms.ValidationError("Add at least one variation.")
        seen = set()
        for form in self.filled():
            data = getattr(form, "cleaned_data", {})
            if not data.get("variation"):
                continue
            key = (
                normalize_name(data["variation"]), normalize_name(data.get("country_of_origin")), data.get("manufacturer")
            )
            if key in seen:
                form.add_error(
                    "variation", "Already in the list. The same name needs a different country or manufacturer."
                )
            seen.add(key)


VariationFormSet = formset_factory(VariationForm, formset=BaseVariationFormSet, extra=2)
