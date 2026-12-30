from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models

from .validators import normalize_identifier, normalize_name


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Category(TimeStampedModel):
    name = models.CharField(max_length=150)
    normalized_name = models.CharField(max_length=150, editable=False)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="subcategories"
    )
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["normalized_name", "parent"], name="uniq_category_name_per_parent"
            ),
        ]
        verbose_name_plural = "Categories"

    def __str__(self):
        return f"{self.parent.name} / {self.name}" if self.parent else self.name

    def clean(self):
        self.normalized_name = normalize_name(self.name)
        if not self.normalized_name:
            raise ValidationError({"name": "Category name is required."})
        # MySQL does not treat NULL as equal in unique indexes, so top-level
        # (parent=None) duplicates must be checked explicitly at the app layer.
        conflict = Category.objects.filter(
            normalized_name=self.normalized_name, parent=self.parent
        ).exclude(pk=self.pk)
        if conflict.exists():
            raise ValidationError({"name": "A category with this name already exists at this level."})


class Brand(TimeStampedModel):
    name = models.CharField(max_length=150)
    normalized_name = models.CharField(max_length=150, unique=True, editable=False)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clean(self):
        self.normalized_name = normalize_name(self.name)
        if not self.normalized_name:
            raise ValidationError({"name": "Brand name is required."})
        # normalized_name isn't a form field, so Django's automatic
        # validate_unique() excludes it from checking (see Category.clean()
        # for the same reasoning) — the duplicate check has to happen here.
        if Brand.objects.filter(normalized_name=self.normalized_name).exclude(pk=self.pk).exists():
            raise ValidationError({"name": "A brand with this name already exists."})


class Manufacturer(TimeStampedModel):
    name = models.CharField(max_length=150)
    normalized_name = models.CharField(max_length=150, unique=True, editable=False)
    country = models.CharField(max_length=100, blank=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clean(self):
        self.normalized_name = normalize_name(self.name)
        if not self.normalized_name:
            raise ValidationError({"name": "Manufacturer name is required."})
        if Manufacturer.objects.filter(normalized_name=self.normalized_name).exclude(pk=self.pk).exists():
            raise ValidationError({"name": "A manufacturer with this name already exists."})


class StorageLocation(TimeStampedModel):
    """Where stock is kept, e.g. area "Front Store", name "Shelf A-1".
    A product has a usual location; each delivery (batch) records where it
    was put away."""

    name = models.CharField("Location", max_length=100, help_text="e.g. Shelf A-1, Rack 3 Bin 2, Cabinet B")
    area = models.CharField(max_length=100, blank=True, help_text="Optional, e.g. Front Store, Warehouse, Stock Room")
    normalized_name = models.CharField(max_length=210, unique=True, editable=False)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["area", "name"]
        verbose_name = "Location"

    def __str__(self):
        return f"{self.area} · {self.name}" if self.area else self.name

    def clean(self):
        self.name = " ".join((self.name or "").split())
        self.area = " ".join((self.area or "").split())
        if not self.name:
            raise ValidationError({"name": "Location name is required."})
        self.normalized_name = normalize_name(f"{self.area}|{self.name}")
        if StorageLocation.objects.filter(normalized_name=self.normalized_name).exclude(pk=self.pk).exists():
            raise ValidationError({"name": "This location already exists in that area."})


class Supplier(TimeStampedModel):
    name = models.CharField(max_length=150)
    normalized_name = models.CharField(max_length=150, unique=True, editable=False)
    contact_person = models.CharField(max_length=150, blank=True)
    contact_number = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    tax_information = models.CharField(max_length=100, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clean(self):
        self.normalized_name = normalize_name(self.name)
        if not self.normalized_name:
            raise ValidationError({"name": "Supplier name is required."})
        if Supplier.objects.filter(normalized_name=self.normalized_name).exclude(pk=self.pk).exists():
            raise ValidationError({"name": "A supplier with this name already exists."})


class ProductAttribute(TimeStampedModel):
    class DataType(models.TextChoices):
        TEXT = "TEXT", "Text"
        NUMBER = "NUMBER", "Number"

    name = models.CharField(max_length=100)
    normalized_name = models.CharField(max_length=100, unique=True, editable=False)
    data_type = models.CharField(max_length=10, choices=DataType.choices, default=DataType.TEXT)
    unit = models.CharField(max_length=20, blank=True, help_text="e.g. mm, V, L")
    applicable_categories = models.ManyToManyField(
        Category, blank=True, related_name="attributes",
        help_text="Leave empty to make this attribute available for every category.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def clean(self):
        self.normalized_name = normalize_name(self.name)
        if not self.normalized_name:
            raise ValidationError({"name": "Attribute name is required."})
        if ProductAttribute.objects.filter(normalized_name=self.normalized_name).exclude(pk=self.pk).exists():
            raise ValidationError({"name": "An attribute with this name already exists."})


class ProductVariationGroup(TimeStampedModel):
    """Links products registered together as variations of one item (colour,
    size, country...). Each variation is a full Product with its own SKU,
    barcode, price and stock."""

    name = models.CharField(max_length=200, help_text="Name shared by all variations.")

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def live_products(self):
        """Its variations, without those in the Trash."""
        return self.products.filter(deleted_at=None)


class LiveProductManager(models.Manager):
    """Products that are not in the Trash (see trash.py)."""

    def get_queryset(self):
        return super().get_queryset().filter(deleted_at=None)


class Product(TimeStampedModel):
    class UnitOfMeasurement(models.TextChoices):
        PIECE = "PCS", "Piece"
        SET = "SET", "Set"
        BOX = "BOX", "Box"
        PAIR = "PAIR", "Pair"
        ROLL = "ROLL", "Roll"
        KILOGRAM = "KG", "Kilogram"
        GRAM = "G", "Gram"
        LITER = "L", "Liter"
        MILLILITER = "ML", "Milliliter"
        METER = "M", "Meter"
        CENTIMETER = "CM", "Centimeter"
        MILLIMETER = "MM", "Millimeter"

    # --- Identifiers ---
    sku = models.CharField(max_length=64, unique=True)
    barcode_number = models.CharField(max_length=64, unique=True, null=True, blank=True)
    name = models.CharField(max_length=200)
    normalized_name = models.CharField(max_length=200, editable=False)
    short_description = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)

    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    brand = models.ForeignKey(
        Brand, on_delete=models.SET_NULL, null=True, blank=True, related_name="products"
    )
    manufacturer = models.ForeignKey(
        Manufacturer, on_delete=models.SET_NULL, null=True, blank=True, related_name="products"
    )
    variation_group = models.ForeignKey(
        ProductVariationGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name="products"
    )
    # e.g. "Red / Large"; reused when registering variations of another item.
    variation_name = models.CharField(max_length=100, blank=True)
    made_by = models.CharField(max_length=150, blank=True)
    country_of_origin = models.CharField(max_length=100, blank=True)

    model_number = models.CharField(max_length=100, blank=True)
    part_number = models.CharField(max_length=100, null=True, blank=True)
    oem_number = models.CharField(max_length=100, null=True, blank=True)
    alternate_part_number = models.CharField(max_length=100, blank=True)
    supplier_part_number = models.CharField(max_length=100, blank=True)

    # --- Physical attributes ---
    color = models.CharField(max_length=50, blank=True)
    material = models.CharField(max_length=100, blank=True)
    finish = models.CharField(max_length=100, blank=True)
    size = models.CharField(max_length=50, blank=True)
    length = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)])
    width = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)])
    height = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)])
    diameter = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)])
    thickness = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)])
    weight = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(0)])
    unit_of_measurement = models.CharField(
        max_length=10, choices=UnitOfMeasurement.choices, default=UnitOfMeasurement.PIECE
    )
    packaging_type = models.CharField(max_length=100, blank=True)
    quantity_per_package = models.PositiveIntegerField(null=True, blank=True)

    # --- Pricing (Decimal only — never float) ---
    cost_price = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    wholesale_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    retail_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    suggested_retail_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    selling_price = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    discounted_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])
    minimum_selling_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)])

    # --- Stock control ---
    # quantity_on_hand is a cached total: it always equals the sum of
    # StockBatch.quantity_remaining for this product. Only stock_fifo.py
    # changes it (recomputed in the same transaction after every receipt or
    # consumption) — never edit it directly.
    quantity_on_hand = models.PositiveIntegerField(default=0)
    reorder_level = models.PositiveIntegerField(default=0)
    # Usual place the item is kept, so staff can find it.
    location = models.ForeignKey(
        "StorageLocation", on_delete=models.SET_NULL, null=True, blank=True, related_name="products",
        help_text="Where this item is usually kept.",
    )

    is_active = models.BooleanField(default=True)
    # In the Trash since; is_active is then False, and restored from the last one.
    deleted_at = models.DateTimeField(null=True, blank=True, editable=False, db_index=True)
    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+"
    )
    active_before_delete = models.BooleanField(default=True, editable=False)
    # blank=True: full_clean() runs on every save, and these become NULL when
    # the user is deleted — that must not make the product uneditable.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    # The first one is the default: used for validation, backups and relations
    # (a receipt still finds its product in the Trash).
    all_objects = models.Manager()
    objects = LiveProductManager()

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # NULL is treated as distinct per-row by MySQL's unique index, so this
            # only enforces uniqueness when both values are actually provided —
            # exactly the "unique when provided, scoped to manufacturer/brand"
            # behavior the spec asks for, without relying on partial/conditional
            # indexes (which MySQL does not support).
            models.UniqueConstraint(fields=["manufacturer", "oem_number"], name="uniq_manufacturer_oem_number"),
            # The same part made in another country is a different product.
            models.UniqueConstraint(
                fields=["brand", "part_number", "country_of_origin"], name="uniq_brand_part_number_country"
            ),
        ]
        indexes = [
            models.Index(fields=["normalized_name"]),
            models.Index(fields=["category"]),
        ]

    def __str__(self):
        return f"{self.name} ({self.sku})"

    def clean(self):
        self.normalized_name = normalize_name(self.name)
        if not self.normalized_name:
            raise ValidationError({"name": "Product name is required."})

        self.sku = (self.sku or "").strip().upper()
        self.barcode_number = normalize_identifier(self.barcode_number)
        self.part_number = normalize_identifier(self.part_number)
        self.oem_number = normalize_identifier(self.oem_number)
        self._check_trash()
        self.barcode_number = self.barcode_number or self._barcode_from_sku()

        if (
            self.minimum_selling_price is not None
            and self.selling_price is not None
            and self.minimum_selling_price > self.selling_price
        ):
            raise ValidationError(
                {"minimum_selling_price": "Minimum selling price cannot exceed the selling price."}
            )

    def _check_trash(self):
        """Codes of products in the Trash stay reserved, so they can be
        restored. Say so, as those products are not listed anywhere."""
        used = {"sku": {"sku": self.sku}, "barcode_number": {"barcode_number": self.barcode_number}}
        if self.brand_id:
            used["part_number"] = {
                "part_number": self.part_number, "brand": self.brand_id, "country_of_origin": self.country_of_origin
            }
        errors = {}
        for field_name, lookup in used.items():
            if not lookup[field_name]:
                continue
            product = Product.all_objects.filter(deleted_at__isnull=False, **lookup).exclude(pk=self.pk).first()
            if product:
                errors[field_name] = (
                    f"'{product.name}' in the Trash uses this. Restore it, delete it permanently, or enter another one."
                )
        if errors:
            raise ValidationError(errors)

    def _barcode_from_sku(self):
        """A blank barcode becomes the SKU, the code labels already print."""
        others = Product.all_objects.exclude(pk=self.pk)
        if not self.sku or others.filter(sku=self.sku).exists():
            return None  # the SKU itself is reported as missing or taken
        if others.filter(barcode_number=self.sku).exists():
            raise ValidationError({"sku": "Another product already uses this as its barcode. Enter a different SKU or barcode."})
        return self.sku

    @staticmethod
    def full_variation_name(main_name, variation_name):
        return f"{main_name} - {variation_name}"

    @property
    def variation_label(self):
        """How this variation is called within its main product: its name, with
        the country or manufacturer when others have the same name."""
        prefix = f"{self.variation_group.name} - " if self.variation_group else ""
        if prefix and self.name.startswith(prefix):
            return self.name[len(prefix):]
        return self.variation_name or self.name

    @property
    def cost_code(self):
        """Cost price as the letter code printed on barcode labels."""
        from .utils import cost_code

        return cost_code(self.cost_price)

    @property
    def all_pictures(self):
        """Pictures to show customers, best first: a variation's own photo,
        then the images of its main product. Uses prefetched images
        ("images", "variation_group__images")."""
        own = sorted_images(self)
        if not self.variation_group_id:
            return own
        return own[:1] + sorted_images(self.variation_group)

    @property
    def primary_image(self):
        return self.images.filter(is_primary=True).first() or self.images.first()


# Each product has one main (primary) image plus up to this many optional images.
OPTIONAL_PRODUCT_IMAGES = 3
MAX_PRODUCT_IMAGES = 1 + OPTIONAL_PRODUCT_IMAGES


def sorted_images(owner):
    """Images of a Product or ProductVariationGroup, the main one first."""
    return sorted(owner.images.all(), key=lambda image: (not image.is_primary, image.sort_order, image.pk))


class VariationGroupImage(models.Model):
    """Images of a main product that has variations (1 main + optional ones).
    Each variation itself has a single photo, a ProductImage."""

    group = models.ForeignKey(ProductVariationGroup, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="products/%Y/%m/")
    is_primary = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "created_at"]

    def __str__(self):
        return f"Image for {self.group.name}"


class ProductImage(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="products/%Y/%m/")
    is_primary = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "created_at"]

    def __str__(self):
        return f"Image for {self.product.name}"


class ProductCompatibility(models.Model):
    class VehicleType(models.TextChoices):
        CAR = "CAR", "Car"
        MOTORCYCLE = "MOTORCYCLE", "Motorcycle"
        TRUCK = "TRUCK", "Truck"
        SUV = "SUV", "SUV"
        VAN = "VAN", "Van"
        BUS = "BUS", "Bus"
        OTHER = "OTHER", "Other"

    class FuelType(models.TextChoices):
        PETROL = "PETROL", "Petrol"
        DIESEL = "DIESEL", "Diesel"
        ELECTRIC = "ELECTRIC", "Electric"
        HYBRID = "HYBRID", "Hybrid"
        LPG = "LPG", "LPG"
        OTHER = "OTHER", "Other"

    class TransmissionType(models.TextChoices):
        MANUAL = "MANUAL", "Manual"
        AUTOMATIC = "AUTOMATIC", "Automatic"
        CVT = "CVT", "CVT"
        OTHER = "OTHER", "Other"

    class DriveType(models.TextChoices):
        FWD = "FWD", "FWD"
        RWD = "RWD", "RWD"
        AWD = "AWD", "AWD"
        FOUR_WD = "4WD", "4WD"

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="compatibilities")
    vehicle_type = models.CharField(max_length=15, choices=VehicleType.choices, default=VehicleType.CAR)
    vehicle_brand = models.CharField(max_length=100, blank=True)
    vehicle_manufacturer = models.CharField(max_length=100, blank=True)
    vehicle_model = models.CharField(max_length=100, blank=True)
    vehicle_variant = models.CharField(max_length=100, blank=True)
    vehicle_generation = models.CharField(max_length=100, blank=True)
    year_from = models.PositiveIntegerField(null=True, blank=True)
    year_to = models.PositiveIntegerField(null=True, blank=True)
    engine_type = models.CharField(max_length=100, blank=True)
    engine_code = models.CharField(max_length=100, blank=True)
    engine_displacement = models.CharField(max_length=50, blank=True)
    fuel_type = models.CharField(max_length=10, choices=FuelType.choices, blank=True)
    transmission_type = models.CharField(max_length=10, choices=TransmissionType.choices, blank=True)
    drive_type = models.CharField(max_length=5, choices=DriveType.choices, blank=True)

    class Meta:
        ordering = ["vehicle_brand", "vehicle_model"]
        verbose_name_plural = "Product compatibilities"

    def __str__(self):
        return f"{self.vehicle_brand} {self.vehicle_model}".strip() or "Compatibility entry"

    def clean(self):
        if self.year_from and self.year_to and self.year_from > self.year_to:
            raise ValidationError({"year_to": "Year To cannot be earlier than Year From."})


class ProductAttributeValue(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="attribute_values")
    attribute = models.ForeignKey(ProductAttribute, on_delete=models.PROTECT, related_name="values")
    value = models.CharField(max_length=255)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "attribute"], name="uniq_product_attribute"),
        ]

    def __str__(self):
        return f"{self.attribute.name}: {self.value}"


class ProductSupplier(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="supplier_links")
    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, related_name="product_links")
    supplier_sku = models.CharField(max_length=100, blank=True)
    supplier_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    is_preferred = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "supplier"], name="uniq_product_supplier"),
        ]

    def __str__(self):
        return f"{self.product.name} — {self.supplier.name}"


class ProductPriceHistory(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="price_history")
    field_name = models.CharField(max_length=50)
    old_price = models.DecimalField(max_digits=12, decimal_places=2, null=True)
    new_price = models.DecimalField(max_digits=12, decimal_places=2)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at"]
        verbose_name_plural = "Product price histories"

    def __str__(self):
        return f"{self.product.sku}: {self.field_name} {self.old_price} -> {self.new_price}"


class StockBatch(models.Model):
    """One delivery of one product. Stock leaves batches in FIFO order
    (oldest date_received, then created_at, then id) — see stock_fifo.py,
    the only code that creates batches or changes quantity_remaining."""

    batch_number = models.CharField(max_length=32, unique=True)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="batches")
    supplier = models.ForeignKey(
        Supplier, on_delete=models.PROTECT, null=True, blank=True, related_name="batches"
    )
    invoice_number = models.CharField("Invoice/DR number", max_length=100, blank=True)
    quantity_received = models.PositiveIntegerField()
    quantity_remaining = models.PositiveIntegerField()
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0)])
    # Unit cost of the product's previous delivery (the batch recorded just
    # before this one), saved at receipt so the cost trend never changes
    # afterwards. Null for the product's first batch.
    previous_unit_cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    date_received = models.DateField()
    expiry_date = models.DateField(null=True, blank=True)
    # Where this delivery was put away.
    location = models.ForeignKey(
        StorageLocation, on_delete=models.SET_NULL, null=True, blank=True, related_name="batches"
    )
    remarks = models.TextField(blank=True)
    is_opening_balance = models.BooleanField(default=False)
    received_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    # Labels are printed per batch. The selling price is fixed on the batch
    # at its first print, so every sticker of this batch shows the same price
    # (old stock keeps matching its old stickers). labels_printed counts the
    # normal prints, which may not exceed quantity_received; reprints and
    # relabels are logged separately (see label_printing.py).
    label_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    labels_printed = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["date_received", "created_at", "id"]  # FIFO order
        verbose_name_plural = "Stock batches"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(quantity_received__gt=0), name="stockbatch_qty_received_gt_0"
            ),
            models.CheckConstraint(
                condition=models.Q(quantity_remaining__lte=models.F("quantity_received")),
                name="stockbatch_remaining_lte_received",
            ),
        ]
        indexes = [
            models.Index(fields=["product", "date_received", "created_at"], name="stockbatch_fifo_idx"),
        ]

    def __str__(self):
        return f"{self.batch_number} — {self.product.sku}"

    @property
    def quantity_used(self):
        return self.quantity_received - self.quantity_remaining

    @property
    def total_cost(self):
        return self.unit_cost * self.quantity_received

    @property
    def status(self):
        if self.quantity_remaining == 0:
            return "Depleted"
        if self.quantity_remaining < self.quantity_received:
            return "Partially used"
        return "Open"

    @property
    def status_badge_class(self):
        return {"Open": "bg-success", "Partially used": "bg-warning text-dark", "Depleted": "bg-secondary"}[
            self.status
        ]

    # --- Labels ---

    @property
    def labels_available(self):
        """Labels this batch may still print normally (one per unit received)."""
        return max(0, self.quantity_received - self.labels_printed)

    @property
    def printed_price(self):
        """Price on this batch's labels: fixed at the first print, else today's price."""
        return self.label_price if self.label_price is not None else self.product.selling_price

    @property
    def label_price_outdated(self):
        return self.label_price is not None and self.label_price != self.product.selling_price

    # --- Cost monitoring ---

    @property
    def cost_code(self):
        """This batch's own cost as the RUBIXPLACE letter code for labels."""
        from .utils import cost_code

        return cost_code(self.unit_cost)

    @property
    def cost_change(self):
        """"FIRST", "LOWER", "HIGHER" or "SAME" versus the previous delivery."""
        if self.previous_unit_cost is None:
            return "FIRST"
        if self.unit_cost < self.previous_unit_cost:
            return "LOWER"
        if self.unit_cost > self.previous_unit_cost:
            return "HIGHER"
        return "SAME"

    @property
    def cost_change_amount(self):
        if self.previous_unit_cost is None:
            return None
        return self.unit_cost - self.previous_unit_cost

    @property
    def cost_change_percent(self):
        if not self.previous_unit_cost:
            return None
        return (self.unit_cost - self.previous_unit_cost) / self.previous_unit_cost * 100

    @property
    def cost_badge(self):
        """(label, css classes) for the cost-change badge."""
        return {
            "LOWER": ("▼ Lower", "bg-success"),
            "HIGHER": ("▲ Higher", "bg-danger"),
            "SAME": ("Same", "bg-secondary"),
            "FIRST": ("First", "bg-light text-dark border"),
        }[self.cost_change]

    @property
    def margin(self):
        """Selling price minus this batch's unit cost (product's current selling price)."""
        return self.product.selling_price - self.unit_cost

    @property
    def margin_percent(self):
        if not self.product.selling_price:
            return None
        return self.margin / self.product.selling_price * 100


class BatchConsumption(models.Model):
    """Units taken out of one batch by one outgoing movement. A FIFO
    consumption that spans several batches writes one row per batch, so the
    exact cost of every movement is known."""

    class MovementType(models.TextChoices):
        SALE = "SALE", "Sale"
        ADJUSTMENT = "ADJUSTMENT", "Adjustment"
        DAMAGED = "DAMAGED", "Damaged"
        EXPIRED = "EXPIRED", "Expired"
        RETURN_TO_SUPPLIER = "RETURN_TO_SUPPLIER", "Return to Supplier"

    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="consumptions")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="batch_consumptions")
    quantity = models.PositiveIntegerField()
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2)  # copied from the batch
    movement_type = models.CharField(max_length=20, choices=MovementType.choices)
    reference = models.CharField(max_length=100, blank=True)
    remarks = models.TextField(blank=True)
    # Where the units were fetched from: the batch's location at that moment
    # (kept as text, so it still reads right if the location is renamed later).
    location_name = models.CharField("Fetched from", max_length=210, blank=True)
    # Sold units the customer brought back (void / return / exchange). Only
    # for SALE rows; never more than quantity. See stock_fifo.return_sold_stock.
    quantity_returned = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="batchconsumption_qty_gt_0"),
            models.CheckConstraint(
                condition=models.Q(quantity_returned__lte=models.F("quantity")),
                name="batchconsumption_returned_lte_qty",
            ),
        ]

    def __str__(self):
        return f"{self.get_movement_type_display()} {self.quantity} from {self.batch.batch_number}"

    @property
    def total_cost(self):
        return self.unit_cost * self.quantity


class InventoryActivityLog(models.Model):
    """Immutable audit trail of inventory activity. Rows are only ever
    created (via services.record_activity / record_product_field_changes),
    never updated or deleted — see apps/inventory/admin.py, which locks the
    Django admin down to read-only for this model, and apps/inventory/views.py,
    which exposes no edit/delete endpoints for it.

    Batch receipts log STOCK_ADDED and batch consumptions log
    STOCK_DEDUCTED / STOCK_ADJUSTED / STOCK_DAMAGED / STOCK_EXPIRED /
    STOCK_RETURNED (see stock_fifo.py), with reference_type="BATCH" and the
    batch number(s). The Shipment action types are not fired yet.
    """

    class Action(models.TextChoices):
        PRODUCT_CREATED = "PRODUCT_CREATED", "Product Created"
        PRODUCT_UPDATED = "PRODUCT_UPDATED", "Product Updated"
        PRODUCT_DEACTIVATED = "PRODUCT_DEACTIVATED", "Product Deactivated"
        PRODUCT_DELETED = "PRODUCT_DELETED", "Product Moved to Trash"
        PRODUCT_RESTORED = "PRODUCT_RESTORED", "Product Restored"
        PRODUCT_PURGED = "PRODUCT_PURGED", "Product Deleted Permanently"
        STOCK_RECEIVED = "STOCK_RECEIVED", "Stock Received"
        STOCK_ADDED = "STOCK_ADDED", "Stock Added"
        STOCK_DEDUCTED = "STOCK_DEDUCTED", "Stock Deducted"
        STOCK_ADJUSTED = "STOCK_ADJUSTED", "Stock Adjusted"
        SHIPMENT_CREATED = "SHIPMENT_CREATED", "Shipment Created"
        SHIPMENT_RECEIVED = "SHIPMENT_RECEIVED", "Shipment Received"
        BATCH_CREATED = "BATCH_CREATED", "Batch Created"
        STOCK_RETURNED = "STOCK_RETURNED", "Stock Returned"
        STOCK_DAMAGED = "STOCK_DAMAGED", "Stock Damaged"
        STOCK_EXPIRED = "STOCK_EXPIRED", "Stock Expired"
        BARCODE_GENERATED = "BARCODE_GENERATED", "Barcode Generated"
        BARCODE_PRINTED = "BARCODE_PRINTED", "Barcode Printed"
        LABELS_REPRINTED = "LABELS_REPRINTED", "Labels Reprinted"
        CUSTOMER_RETURN = "CUSTOMER_RETURN", "Customer Return"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="inventory_activity_logs"
    )
    action = models.CharField(max_length=30, choices=Action.choices)

    product = models.ForeignKey(
        Product, on_delete=models.SET_NULL, null=True, blank=True, related_name="activity_logs"
    )
    # Snapshotted so the log still reads correctly even if the product is
    # later renamed, re-SKU'd, or deleted.
    product_name_snapshot = models.CharField(max_length=200, blank=True)
    sku_snapshot = models.CharField(max_length=64, blank=True)
    barcode_snapshot = models.CharField(max_length=64, blank=True)

    quantity_before = models.IntegerField(null=True, blank=True)
    quantity_changed = models.IntegerField(null=True, blank=True)
    quantity_after = models.IntegerField(null=True, blank=True)

    # The business date the activity pertains to (e.g. the date stock was
    # actually received, which may be entered a day or two after the fact) —
    # distinct from created_at below, which is the immutable system
    # timestamp of when this audit row was written. Left null for actions
    # with no meaningful business date (product create/update, barcode
    # printing); the log list view falls back to created_at's date for those.
    activity_date = models.DateField(null=True, blank=True)

    # Loose text linkage rather than hard FKs, since Batch/Shipment models
    # don't exist yet — see the class docstring.
    reference_type = models.CharField(max_length=30, blank=True)
    reference_id = models.CharField(max_length=100, blank=True)

    field_name = models.CharField(max_length=50, blank=True)
    previous_value = models.CharField(max_length=255, blank=True)
    new_value = models.CharField(max_length=255, blank=True)

    remarks = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["action"]),
            models.Index(fields=["user"]),
            models.Index(fields=["product"]),
            models.Index(fields=["created_at"]),
            models.Index(fields=["activity_date"]),
        ]

    def __str__(self):
        label = self.product_name_snapshot or self.sku_snapshot or "—"
        return f"{self.get_action_display()} — {label} @ {self.created_at:%Y-%m-%d %H:%M}"
