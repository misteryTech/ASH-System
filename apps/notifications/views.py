from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from apps.accounts.decorators import role_required
from apps.accounts.models import User

from .models import Notification

# Owners monitor the business through the same feed as Administrators;
# Inventory In-Charges receive the stock alerts.
notifications_required = role_required(User.Roles.ADMIN, User.Roles.OWNER, User.Roles.INVENTORY, User.Roles.ACCOUNTING)


@notifications_required
def notification_list(request):
    notifications = request.user.notifications.all()
    status = request.GET.get("status", "")
    category = request.GET.get("category", "")
    if status == "unread":
        notifications = notifications.filter(is_read=False)
    else:
        status = ""
    if category in Notification.Category.values:
        notifications = notifications.filter(category=category)
    else:
        category = ""

    page_obj = Paginator(notifications, 25).get_page(request.GET.get("page"))
    return render(
        request,
        "notifications/notification_list.html",
        {
            "page_obj": page_obj,
            "status": status,
            "category": category,
            "categories": Notification.Category.choices,
            "unread_total": request.user.notifications.filter(is_read=False).count(),
        },
    )


@notifications_required
def notification_open(request, pk):
    """Mark one notification read and go to what it is about."""
    notification = get_object_or_404(Notification, pk=pk, recipient=request.user)
    if not notification.is_read:
        notification.is_read = True
        notification.read_at = timezone.now()
        notification.save(update_fields=["is_read", "read_at"])
    if notification.url and url_has_allowed_host_and_scheme(notification.url, allowed_hosts={request.get_host()}):
        return redirect(notification.url)
    return redirect("notifications:list")


@notifications_required
def notification_mark_all_read(request):
    if request.method == "POST":
        updated = request.user.notifications.filter(is_read=False).update(is_read=True, read_at=timezone.now())
        if updated:
            messages.success(request, f"Marked {updated} notification{'s' if updated != 1 else ''} as read.")
        next_url = request.POST.get("next", "")
        if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
            return redirect(next_url)
    return redirect("notifications:list")
