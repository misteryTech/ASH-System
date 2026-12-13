import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from io import BytesIO

import barcode
from barcode.writer import ImageWriter


def generate_barcode_png(value):
    """Render a Code128 barcode for `value` as PNG bytes, generated in
    memory — never stored as an uploaded file."""
    code128 = barcode.get("code128", value, writer=ImageWriter())
    buffer = BytesIO()
    code128.write(
        buffer,
        options={"write_text": True, "module_height": 10.0, "font_size": 9, "quiet_zone": 2},
    )
    return buffer.getvalue()


def barcode_value_for(product):
    return product.barcode_number or product.sku


# Printed labels carry the selling price they were printed with, after a "*":
# "BRK-001*125.00". The POS compares it with the current price when scanned,
# so an old label after a price change is caught at the counter.
LABEL_PRICE_SEPARATOR = "*"
_LABEL_PRICE = re.compile(r"^(?P<code>.+)\*(?P<price>\d{1,9}\.\d{2})$")


def label_barcode_value(product, price=None):
    price = product.selling_price if price is None else price
    return f"{barcode_value_for(product)}{LABEL_PRICE_SEPARATOR}{Decimal(price):.2f}"


def split_label_code(value):
    """Split a scanned label value into (product code, printed price).
    A plain code comes back as (value, None)."""
    value = (value or "").strip()
    match = _LABEL_PRICE.match(value)
    if not match:
        return value, None
    try:
        return match["code"], Decimal(match["price"])
    except InvalidOperation:
        return value, None


# Secret letter code for the cost price printed on labels ("RUBIXPLACE"):
# 1=r 2=u 3=b 4=i 5=x 6=p 7=l 8=a 9=c 0=e
COST_CODE_LETTERS = str.maketrans("1234567890", "rubixplace")


def cost_code(value):
    """Encode a price as letters, e.g. 1250 -> "ruxe", 125.50 -> "rux.xe".

    Centavos are only included when non-zero. Returns "" for None.
    """
    if value is None:
        return ""
    whole, _, cents = f"{value:.2f}".partition(".")
    code = whole.translate(COST_CODE_LETTERS)
    if cents != "00":
        code += "." + cents.translate(COST_CODE_LETTERS)
    return code


@dataclass(frozen=True)
class Label:
    """One printed label. With a batch, the label shows that batch's number and
    the cost code of the batch's own unit cost (so a batch bought at ₱1,250
    always prints "ruxe", even after the product's cost changes) and the
    selling price fixed on the batch at its first print. Without a batch it is
    the plain product label. The barcode is always the product's barcode plus
    the printed price, so scanning still finds the product and the POS can
    spot an outdated sticker."""

    product: object
    batch: object = None

    @property
    def cost_code(self):
        return self.batch.cost_code if self.batch is not None else self.product.cost_code

    @property
    def price(self):
        return self.batch.printed_price if self.batch is not None else self.product.selling_price

    @property
    def barcode_url(self):
        from django.urls import reverse

        if self.batch is not None:
            return reverse("inventory:stock_batch_barcode_image", args=[self.batch.pk])
        return reverse("inventory:product_barcode_image", args=[self.product.pk]) + "?label=1"
