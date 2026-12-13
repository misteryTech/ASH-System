from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from apps.notifications import services as notify

from . import password_reset
from .decorators import admin_required
from .forms import (
    LoginForm,
    PasswordResetRequestForm,
    ProfileForm,
    UserCreateForm,
    UserEditForm,
    UserPasswordChangeForm,
)
from .models import PasswordResetRequest, RolePermission, User
from .permissions import DESCRIPTIONS, EDITABLE_ROLES, Permission, role_permission_map, with_implied


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard:index")

    if request.method == "POST":
        form = LoginForm(request, data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            if not request.POST.get("remember_me"):
                request.session.set_expiry(0)
            messages.success(request, f"Welcome back, {user.get_full_name() or user.username}!")
            next_url = request.POST.get("next") or request.GET.get("next")
            # Only follow `next` to this site, never to an outside address.
            if next_url and url_has_allowed_host_and_scheme(
                next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
            ):
                return redirect(next_url)
            return redirect("dashboard:index")
        errors = form.non_field_errors()
        messages.error(request, errors[0] if errors else "Invalid username/email or password.")
    else:
        form = LoginForm(request)

    return render(request, "accounts/login.html", {"form": form})


def logout_view(request):
    if request.user.is_authenticated:
        logout(request)
        messages.success(request, "You have been logged out successfully.")
    return redirect("accounts:login")


@login_required
def profile_view(request):
    if request.method == "POST":
        form = ProfileForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, "Profile updated successfully.")
            return redirect("accounts:profile")
        messages.error(request, "Please correct the errors below.")
    else:
        form = ProfileForm(instance=request.user)

    return render(request, "accounts/profile.html", {"form": form})


@login_required
def change_password_view(request):
    if request.method == "POST":
        form = UserPasswordChangeForm(user=request.user, data=request.POST)
        if form.is_valid():
            user = form.save()
            update_session_auth_hash(request, user)
            was_forced = user.must_change_password
            # The session key is rotated on password change; keep it as the active one.
            User.objects.filter(pk=user.pk).update(
                active_session_key=request.session.session_key, must_change_password=False
            )
            messages.success(request, "Password changed successfully.")
            return redirect("dashboard:index" if was_forced else "accounts:profile")
        messages.error(request, "Please correct the errors below.")
    else:
        form = UserPasswordChangeForm(user=request.user)

    return render(request, "accounts/change_password.html", {"form": form})


@admin_required
def register_redirect(request):
    return redirect("accounts:user_create")


def _is_last_active_admin(user_obj):
    if user_obj.role != User.Roles.ADMIN or not user_obj.is_active:
        return False
    return not User.objects.filter(role=User.Roles.ADMIN, is_active=True).exclude(pk=user_obj.pk).exists()


@admin_required
def user_list_view(request):
    query = request.GET.get("q", "").strip()
    role_filter = request.GET.get("role", "").strip()
    status_filter = request.GET.get("status", "").strip()

    users = User.objects.all()
    if query:
        users = users.filter(
            Q(username__icontains=query)
            | Q(email__icontains=query)
            | Q(first_name__icontains=query)
            | Q(last_name__icontains=query)
        )
    if role_filter:
        users = users.filter(role=role_filter)
    if status_filter == "active":
        users = users.filter(is_active=True)
    elif status_filter == "inactive":
        users = users.filter(is_active=False)

    context = {
        "users": users,
        "query": query,
        "role_filter": role_filter,
        "status_filter": status_filter,
        "roles": User.Roles.choices,
    }
    return render(request, "users/user_list.html", context)


@admin_required
def user_create_view(request):
    if request.method == "POST":
        form = UserCreateForm(request.POST)
        if form.is_valid():
            user = form.save()
            notify.user_changed(user, request.user, "created")
            messages.success(request, f"User '{user.username}' created successfully.")
            return redirect("accounts:user_list")
        messages.error(request, "Please correct the errors below.")
    else:
        form = UserCreateForm()

    return render(request, "users/user_create.html", {"form": form})


@admin_required
def user_detail_view(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    return render(request, "users/user_detail.html", {"user_obj": user_obj})


@admin_required
def user_edit_view(request, pk):
    user_obj = get_object_or_404(User, pk=pk)
    was_last_admin = _is_last_active_admin(user_obj)

    if request.method == "POST":
        form = UserEditForm(request.POST, instance=user_obj)
        if form.is_valid():
            new_role = form.cleaned_data["role"]
            new_active = form.cleaned_data["is_active"]
            if was_last_admin and (new_role != User.Roles.ADMIN or not new_active):
                messages.error(
                    request, "Cannot change the role or deactivate the last active Administrator."
                )
            else:
                was_active = User.objects.filter(pk=user_obj.pk).values_list("is_active", flat=True).first()
                form.save()
                if was_active and not user_obj.is_active:
                    action = "deactivated"
                elif not was_active and user_obj.is_active:
                    action = "reactivated"
                else:
                    action = "updated"
                notify.user_changed(user_obj, request.user, action)
                messages.success(request, f"User '{user_obj.username}' updated successfully.")
                return redirect("accounts:user_detail", pk=user_obj.pk)
        else:
            messages.error(request, "Please correct the errors below.")
    else:
        form = UserEditForm(instance=user_obj)

    return render(request, "users/user_edit.html", {"form": form, "user_obj": user_obj})


@admin_required
def user_toggle_status_view(request, pk):
    user_obj = get_object_or_404(User, pk=pk)

    if request.method != "POST":
        return redirect("accounts:user_detail", pk=pk)

    if user_obj.is_active and _is_last_active_admin(user_obj):
        messages.error(request, "Cannot deactivate the last active Administrator.")
        return redirect("accounts:user_detail", pk=pk)

    user_obj.is_active = not user_obj.is_active
    user_obj.save(update_fields=["is_active"])
    notify.user_changed(user_obj, request.user, "reactivated" if user_obj.is_active else "deactivated")
    status = "activated" if user_obj.is_active else "deactivated"
    messages.success(request, f"User '{user_obj.username}' has been {status} successfully.")
    return redirect("accounts:user_detail", pk=pk)


# ---------- Staff Directory & Roles & Permissions ----------


@admin_required
def staff_directory_view(request):
    """Every registered staff member, grouped by role."""
    granted = role_permission_map()
    users = list(User.objects.order_by("first_name", "last_name", "username"))
    groups = []
    for role, label in User.Roles.choices:
        members = [u for u in users if u.role == role]
        if role == User.Roles.ADMIN:
            access = ["Full access to everything"]
        else:
            access = [Permission(p).label for p in Permission.values if role in granted.get(p, set())]
        groups.append(
            {
                "role": role,
                "label": label,
                "members": members,
                "active_count": sum(u.is_active for u in members),
                "access": access,
            }
        )
    return render(
        request,
        "users/staff_directory.html",
        {
            "groups": groups,
            "total": len(users),
            "total_active": sum(u.is_active for u in users),
        },
    )


@admin_required
def role_permissions_view(request):
    current = {
        (role, perm) for perm, roles in role_permission_map().items() for role in roles if role in EDITABLE_ROLES
    }

    if request.method == "POST":
        wanted = with_implied(
            {
                (role, perm)
                for role in EDITABLE_ROLES
                for perm in Permission.values
                if request.POST.get(f"{role}:{perm}")
            }
        )
        added, removed = wanted - current, current - wanted
        if added or removed:
            with transaction.atomic():
                for role, perm in removed:
                    RolePermission.objects.filter(role=role, permission=perm).delete()
                RolePermission.objects.bulk_create(
                    [RolePermission(role=role, permission=perm) for role, perm in added]
                )
                notify.role_permissions_changed(request.user, added, removed)
            messages.success(request, "Role permissions saved. They apply right away.")
        else:
            messages.info(request, "No changes to save.")
        return redirect("accounts:role_permissions")

    role_labels = dict(User.Roles.choices)
    rows = [
        {
            "key": perm,
            "label": label,
            "description": DESCRIPTIONS[perm],
            "cells": [
                {"role": role, "name": f"{role}:{perm}", "checked": (role, perm) in current}
                for role in EDITABLE_ROLES
            ],
        }
        for perm, label in Permission.choices
    ]
    return render(
        request,
        "users/role_permissions.html",
        {"rows": rows, "roles": [(role, role_labels[role]) for role in EDITABLE_ROLES]},
    )


# ---------- Password reset requests ----------

RESET_REQUEST_SENT = (
    "Your request has been sent. If the account exists, an Administrator will reset your password "
    "and give you a temporary one. You'll be asked to choose a new password when you log in."
)


def _client_ip(request):
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    return forwarded.split(",")[0].strip() if forwarded else request.META.get("REMOTE_ADDR")


def password_reset_request_view(request):
    """Public "Forgot password?" page. Always shows the same result so it can't
    be used to find out which accounts exist."""
    if request.user.is_authenticated:
        return redirect("dashboard:index")

    if request.method == "POST":
        form = PasswordResetRequestForm(request.POST)
        if form.is_valid():
            try:
                password_reset.submit_request(
                    form.cleaned_data["identifier"], form.cleaned_data["message"], _client_ip(request)
                )
            except password_reset.TooManyRequests:
                messages.error(request, "Too many requests from this device. Please try again in an hour.")
                return render(request, "accounts/password_reset_request.html", {"form": form})
            messages.success(request, RESET_REQUEST_SENT)
            return redirect("accounts:login")
    else:
        form = PasswordResetRequestForm(initial={"identifier": request.GET.get("u", "")})

    return render(request, "accounts/password_reset_request.html", {"form": form})


@admin_required
def password_request_list_view(request):
    status = request.GET.get("status", PasswordResetRequest.Status.PENDING)
    requests_qs = PasswordResetRequest.objects.select_related("user", "handled_by")
    if status in PasswordResetRequest.Status.values:
        requests_qs = requests_qs.filter(status=status)
    else:
        status = ""
    page_obj = Paginator(requests_qs, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "users/password_request_list.html",
        {
            "page_obj": page_obj,
            "status": status,
            "statuses": PasswordResetRequest.Status.choices,
            "pending_count": PasswordResetRequest.objects.filter(status=PasswordResetRequest.Status.PENDING).count(),
        },
    )


@admin_required
def password_request_approve_view(request, pk):
    reset_request = get_object_or_404(PasswordResetRequest.objects.select_related("user"), pk=pk)
    if request.method != "POST":
        return redirect("accounts:password_request_list")
    try:
        temporary_password = password_reset.approve_request(reset_request, request.user, request.POST.get("note", ""))
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("accounts:password_request_list")
    # Rendered directly (not stored in a message or session) so the temporary
    # password is shown exactly once.
    response = render(
        request,
        "users/password_request_done.html",
        {"reset_request": reset_request, "temporary_password": temporary_password},
    )
    response["Cache-Control"] = "no-store"
    return response


@admin_required
def password_request_reject_view(request, pk):
    reset_request = get_object_or_404(PasswordResetRequest.objects.select_related("user"), pk=pk)
    if request.method == "POST":
        try:
            password_reset.reject_request(reset_request, request.user, request.POST.get("note", ""))
            messages.success(request, f"Password reset request from '{reset_request.user.username}' rejected.")
        except ValueError as exc:
            messages.error(request, str(exc))
    return redirect("accounts:password_request_list")
