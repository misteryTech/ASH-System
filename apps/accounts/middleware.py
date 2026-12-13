from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect, render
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


class StaffDeviceMiddleware:
    """Other devices on the network may open only the public pages: the Shop
    (front page), customers' order pages and the queue display, plus the
    pictures those pages show. Everything else (login, dashboard, POS, ...)
    opens only on staff devices: this computer, plus the addresses listed in
    STAFF_DEVICE_IPS (.env, comma separated; single IPs or ranges like
    192.168.1.0/24). Other devices get a "not found" page.

    Sets request.is_staff_device for templates (e.g. the Shop logo only
    links to the login page on staff devices)."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.networks = staff_networks()

    def __call__(self, request):
        request.is_staff_device = is_staff_address(request.META.get("REMOTE_ADDR", ""), self.networks)
        if not request.is_staff_device and not is_public_path(request.path_info):
            return render(request, "public_only.html", status=404)
        return self.get_response(request)


def staff_networks():
    import ipaddress

    from django.conf import settings

    networks = []
    for entry in getattr(settings, "STAFF_DEVICE_IPS", ()):
        try:
            networks.append(ipaddress.ip_network(entry.strip(), strict=False))
        except ValueError:
            continue  # a typo in .env must not lock everyone out
    return networks


def is_staff_address(address, networks):
    import ipaddress

    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if ip.is_loopback:  # this computer
        return True
    if getattr(ip, "ipv4_mapped", None):
        ip = ip.ipv4_mapped
    return any(ip.version == net.version and ip in net for net in networks)


def is_public_path(path):
    from django.conf import settings

    if path == "/":
        return True
    return any(path.startswith(prefix) for prefix in settings.PUBLIC_PATH_PREFIXES)
