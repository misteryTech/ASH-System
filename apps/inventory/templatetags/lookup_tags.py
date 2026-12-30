from django import template

from apps.inventory.forms import QUICK_ADD_FORMS

register = template.Library()


@register.inclusion_tag("inventory/_lookup_quick_add.html")
def lookup_quick_add(*kinds):
    """The "+ New" windows for the given lookups, e.g.
    {% lookup_quick_add "category" "brand" %}."""
    windows = []
    for kind in kinds:
        form_class = QUICK_ADD_FORMS[kind]
        form = form_class(auto_id=f"qa-{kind}-%s")
        del form.fields["is_active"]  # always added as active
        windows.append({"kind": kind, "title": form_class._meta.model._meta.verbose_name.title(), "form": form})
    return {"windows": windows}
