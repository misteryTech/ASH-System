from django.core.cache import cache
from django.utils import timezone

from .services import check_accounting_alerts, check_expiring_batches

DROPDOWN_SIZE = 5


def _is_admin(user):
    return user.is_authenticated and (user.is_superuser or getattr(user, "is_administrator", False))


def _gets_notifications(user):
    """Administrators and Owners get every alert; Inventory In-Charges get the
    stock alerts (low, out of stock, expiring); Accounting gets credit limit
    requests."""
    from apps.accounts.models import User

    return _is_admin(user) or (
        user.is_authenticated and getattr(user, "role", None) in (User.Roles.OWNER, User.Roles.INVENTORY, User.Roles.ACCOUNTING)
    )


def notifications(request):
    """Bell data for the header (Administrators, Owners, Inventory In-Charges and Accounting)."""
    user = getattr(request, "user", None)
    if user is None or not _gets_notifications(user):
        return {}

    # Expiry and accounting alerts are time-based, so check them at most once a day (per server process)
    # when an Administrator is using the app. `manage.py check_notifications`
    # does the same and can be scheduled instead.
    if cache.add(f"notifications:expiry-check:{timezone.localdate().isoformat()}", True, timeout=60 * 60 * 26):
        check_expiring_batches()
        check_accounting_alerts()

    from apps.accounts.models import PasswordResetRequest

    unread = user.notifications.filter(is_read=False)
    return {
        "pending_password_requests": PasswordResetRequest.objects.filter(
            status=PasswordResetRequest.Status.PENDING
        ).count()
        if _is_admin(user)
        else 0,
        "notif_enabled": True,
        "notif_unread_count": unread.count(),
        "notif_recent": list(user.notifications.all()[:DROPDOWN_SIZE]),
    }
