from django.utils.functional import cached_property

from apps.accounts.permissions import Permission, user_can


class PendingCreditRequests:
    """Sidebar badge: credit limit requests waiting for this approver.
    Counted only when a template reads it."""

    @cached_property
    def count(self):
        from .models import CreditLimitRequest

        return CreditLimitRequest.objects.filter(status=CreditLimitRequest.Status.PENDING).count()


class WaitingCounterOrders:
    """Sidebar badge: Shop orders waiting at the counter today."""

    @cached_property
    def count(self):
        from django.utils import timezone

        from .models import CounterOrder

        return CounterOrder.objects.filter(
            status=CounterOrder.Status.PENDING, order_date=timezone.localdate()
        ).count()


def credit_requests(request):
    """Sidebar badges for the Sales group (counted only when shown)."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    context = {}
    if user_can(user, Permission.CUSTOMERS_CREDIT, request):
        context["pending_credit_requests"] = PendingCreditRequests()
    if user_can(user, Permission.POS_SELL, request):
        context["waiting_counter_orders"] = WaitingCounterOrders()
    return context
