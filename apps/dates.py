from django.utils import dateparse


def parse_date(value):
    """The date in `value` ("2026-12-30"), or None when it isn't one. Django's
    own parse_date raises on impossible dates such as 2026-02-30."""
    try:
        return dateparse.parse_date(value)
    except ValueError:
        return None
