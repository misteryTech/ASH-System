from django import template

from apps.inventory.models import StorageLocation

register = template.Library()


@register.simple_tag
def location_areas():
    """Areas already in use, offered as suggestions when adding a location."""
    return list(
        StorageLocation.objects.exclude(area="").values_list("area", flat=True).distinct().order_by("area")
    )
