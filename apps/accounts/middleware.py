from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import Resolver404, resolve
from django.utils import timezone

from .models import User

ACTIVITY_WRITE_INTERVAL = timedelta(seconds=60)


class SingleSessionMiddleware:
    """Keep one live session per account and track its last activity."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated:
            session_key = request.session.session_key
            now = timezone.now()
            if not user.active_session_key:
                # Sessions created before this feature existed: adopt the current one.
                User.objects.filter(pk=user.pk).update(active_session_key=session_key, last_activity=now)
            elif user.active_session_key != session_key:
                logout(request)
                messages.warning(
                    request, "You were signed out because this account was logged in on another device."
                )
                return redirect("accounts:login")
            elif not user.last_activity or now - user.last_activity > ACTIVITY_WRITE_INTERVAL:
                User.objects.filter(pk=user.pk).update(last_activity=now)
        return self.get_response(request)


class ForcePasswordChangeMiddleware:
    """A user signed in with a temporary password (from an approved reset
    request) can only reach Change Password and Logout until they pick a new one."""

    ALLOWED_URL_NAMES = {"accounts:change_password", "accounts:logout"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = request.user
        if user.is_authenticated and getattr(user, "must_change_password", False):
            try:
                view_name = resolve(request.path_info).view_name
            except Resolver404:
                view_name = ""
            if view_name not in self.ALLOWED_URL_NAMES and not request.path_info.startswith(("/static/", "/media/")):
                messages.warning(request, "You're using a temporary password. Please choose a new password to continue.")
                return redirect("accounts:change_password")
        return self.get_response(request)
