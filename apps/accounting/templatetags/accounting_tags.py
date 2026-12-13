from decimal import Decimal, InvalidOperation

from django import template

register = template.Library()


@register.filter
def peso(value, blank_zero=False):
    """₱1,234.50; negatives in brackets: (₱1,234.50). '' stays ''.
    {{ x|peso:True }} shows a zero as a dash."""
    if value is None or value == "":
        return ""
    try:
        value = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return value
    if blank_zero and not value:
        return "—"
    text = f"₱{abs(value):,.2f}"
    return f"({text})" if value < 0 else text


@register.filter
def get_item(mapping, key):
    try:
        return mapping.get(key, "")
    except AttributeError:
        return ""
