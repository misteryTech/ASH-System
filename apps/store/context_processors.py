from .models import get_branding


def branding(request):
    """`store.name` and `store.icon_url` on every page, including the login page."""
    return {"store": get_branding()}
