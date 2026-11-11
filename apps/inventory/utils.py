from dataclasses import dataclass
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
    always prints "ruxe", even after the product's cost changes). Without a
    batch it is the plain product label. The barcode is always the product's
    barcode, so scanning still finds the product."""

    product: object
    batch: object = None

    @property
    def cost_code(self):
        return self.batch.cost_code if self.batch is not None else self.product.cost_code
