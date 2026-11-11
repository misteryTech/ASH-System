from django.core.cache import cache
from django.utils import timezone

from .services import check_expiring_batches

DROPDOWN_SIZE = 5


def _is_admin(user):
    return user.is_authenticated and (user.is_superuser or getattr(user, "is_administrator", False))


def notifications(request):
    """Bell data for the header (Administrators only)."""
    user = getattr(request, "user", None)
    if user is None or not _is_admin(user):
        return {}

    # Expiry is time-based, so check it at most once a day (per server process)
    # when an Administrator is using the app. `manage.py check_notifications`
    # does the same and can be scheduled instead.
    if cache.add(f"notifications:expiry-check:{timezone.localdate().isoformat()}", True, timeout=60 * 60 * 26):
        check_expiring_batches()

    from apps.accounts.models import PasswordResetRequest

    unread = user.notifications.filter(is_read=False)
    return {
        "pending_password_requests": PasswordResetRequest.objects.filter(
            status=PasswordResetRequest.Status.PENDING
        ).count(),
        "notif_enabled": True,
        "notif_unread_count": unread.count(),
        "notif_recent": list(user.notifications.all()[:DROPDOWN_SIZE]),
    }
