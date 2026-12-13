"""{% versioned_static 'assets/js/pos.js' %} -> /static/assets/js/pos.js?v=<mtime>

The ?v= changes whenever the file changes, so browsers load the new script
after an update instead of a stale cached copy."""

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def versioned_static(path):
    url = static(path)
    found = finders.find(path)
    if not found:
        return url
    import os

    try:
        version = int(os.path.getmtime(found))
    except OSError:
        return url
    return f"{url}?v={version}"
