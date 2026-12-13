"""Password reset by Administrator approval (no email needed).

1. A user who forgot their password submits a request from the login page.
   The response is always the same, whether or not the account exists, so the
   form can't be used to discover usernames.
2. Administrators are notified and approve or reject it.
3. Approving sets a one-time temporary password (shown once to the admin, to
   hand to the user in person), signs the user out everywhere, and forces a
   password change at their next login.
"""

import secrets

from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.notifications import services as notify

from .models import PasswordResetRequest, User

MAX_REQUESTS_PER_IP_PER_HOUR = 5
# No 0/O/1/l/I so the temporary password is easy to read out and type.
_TEMP_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"


class TooManyRequests(Exception):
    pass


def _find_user(identifier):
    identifier = (identifier or "").strip()
    if not identifier:
        return None
    return User.objects.filter(Q(username__iexact=identifier) | Q(email__iexact=identifier)).first()


def submit_request(identifier, message="", ip_address=None):
    """Record a reset request if the account exists and is active and has no
    request already pending. Returns the request or None — callers must show
    the same response either way."""
    if ip_address:
        key = f"pwreset:ip:{ip_address}"
        cache.add(key, 0, timeout=60 * 60)
        if cache.incr(key) > MAX_REQUESTS_PER_IP_PER_HOUR:
            raise TooManyRequests

    user = _find_user(identifier)
    if user is None or not user.is_active:
        return None
    if user.password_reset_requests.filter(status=PasswordResetRequest.Status.PENDING).exists():
        return None

    with transaction.atomic():
        reset_request = PasswordResetRequest.objects.create(
            user=user, identifier=identifier.strip()[:254], message=(message or "").strip()[:1000],
            ip_address=ip_address,
        )
        notify.notify_admins(
            category=notify.Category.USER,
            level=notify.Level.WARNING,
            title=f"Password reset requested: {user.username}",
            message=(
                f"{user.get_full_name() or user.username} ({user.get_role_display()}) asked for a password reset."
                + (f' Message: "{reset_request.message}"' if reset_request.message else "")
            ),
            url=reverse("accounts:password_request_list"),
            owners=False,  # an Administrator task
            exclude=user,
        )
    return reset_request


def generate_temporary_password(length=10):
    while True:
        password = "".join(secrets.choice(_TEMP_ALPHABET) for _ in range(length))
        # Mix of letters and digits so it passes the password validators.
        if any(c.isdigit() for c in password) and any(c.isalpha() for c in password):
            return password


def _end_sessions(user):
    if user.active_session_key:
        Session.objects.filter(session_key=user.active_session_key).delete()
    User.objects.filter(pk=user.pk).update(active_session_key="")


def approve_request(reset_request, admin, note=""):
    """Set a temporary password and return it (plain text, to show once)."""
    if reset_request.status != PasswordResetRequest.Status.PENDING:
        raise ValueError("This request has already been handled.")
    temporary_password = generate_temporary_password()
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=reset_request.user_id)
        user.set_password(temporary_password)
        user.must_change_password = True
        user.save(update_fields=["password", "must_change_password"])
        _end_sessions(user)

        reset_request.status = PasswordResetRequest.Status.APPROVED
        reset_request.handled_by = admin
        reset_request.handled_at = timezone.now()
        reset_request.admin_note = (note or "").strip()
        reset_request.save(update_fields=["status", "handled_by", "handled_at", "admin_note"])

        notify.notify_admins(
            category=notify.Category.USER,
            title=f"Password reset approved: {user.username}",
            message=f"{admin.get_full_name() or admin.username} set a temporary password for {user.username}.",
            url=reverse("accounts:password_request_list") + "?status=APPROVED",
            owners=False,
            exclude=admin,
        )
    return temporary_password


def reject_request(reset_request, admin, note=""):
    if reset_request.status != PasswordResetRequest.Status.PENDING:
        raise ValueError("This request has already been handled.")
    reset_request.status = PasswordResetRequest.Status.REJECTED
    reset_request.handled_by = admin
    reset_request.handled_at = timezone.now()
    reset_request.admin_note = (note or "").strip()
    reset_request.save(update_fields=["status", "handled_by", "handled_at", "admin_note"])
