"""Credit limit requests: a cashier asks, the Owner or Accounting decides.

Only users with the "Set credit limits" permission (Owner and Accounting by
default; Administrators always) change a customer's credit limit, either
by approving a request or by setting the limit directly. Every step is
written to the customer's log."""

from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.notifications import services as notify

from .customer_log import peso
from .models import CreditLimitRequest, Customer, CustomerLog

CENT = Decimal("0.01")
MAX_LIMIT = Decimal("9999999999.99")


class CreditRequestError(Exception):
    pass


def _name(user):
    return (user.get_full_name() or user.username) if user else ""


def _amount(value, what="credit limit"):
    try:
        amount = Decimal(str(value).replace(",", "").strip()).quantize(CENT)
    except (InvalidOperation, TypeError, ValueError):
        raise CreditRequestError(f"Enter the {what}.")
    if not amount.is_finite() or amount < 0 or amount > MAX_LIMIT:
        raise CreditRequestError(f"Enter a valid {what}.")
    return amount


def _log(customer, user, action, text):
    CustomerLog.objects.create(
        customer=customer, action=action, description=text[:255], user=user, user_name=_name(user),
    )


def pending_for(customer):
    return customer.credit_requests.filter(status=CreditLimitRequest.Status.PENDING).first()


def request_limit(*, customer, amount, reason, user):
    """A cashier asks for a new credit limit. Returns the request."""
    amount = _amount(amount)
    reason = (reason or "").strip()
    if amount <= 0:
        raise CreditRequestError("The credit limit asked for must be more than ₱0.00.")
    if not reason:
        raise CreditRequestError("Say why the customer needs this credit limit.")
    with transaction.atomic():
        locked = Customer.objects.select_for_update().get(pk=customer.pk)
        if not locked.is_active:
            raise CreditRequestError(f"{locked.name} is inactive.")
        if not locked.has_id_on_file:
            raise CreditRequestError("Add the customer's ID (type and number) before asking for credit.")
        if amount == locked.credit_limit:
            raise CreditRequestError(f"{locked.name}'s credit limit is already {peso(amount)}.")
        if pending_for(locked):
            raise CreditRequestError(f"{locked.name} already has a request waiting for approval.")
        request = CreditLimitRequest.objects.create(
            customer=locked, current_limit=locked.credit_limit, requested_limit=amount, reason=reason[:1000],
            requested_by=user, requested_by_name=_name(user),
        )
        _log(locked, user, CustomerLog.Action.CREDIT_REQUEST,
             f"Asked for credit limit {peso(amount)} (now {peso(locked.credit_limit)}): {reason}")
        notify.credit_limit_requested(request)
    return request


def _apply_limit(customer, amount, user, why):
    old = customer.credit_limit
    customer.credit_limit = amount
    customer.save(update_fields=["credit_limit", "updated_at"])
    CustomerLog.objects.create(
        customer=customer, action=CustomerLog.Action.CREDIT_LIMIT,
        description=f"Credit limit {peso(old)} → {peso(amount)} ({why})"[:255],
        changes=[{"field": "Credit limit", "old": peso(old), "new": peso(amount)}],
        user=user, user_name=_name(user),
    )
    notify.customer_credit_changed(customer, user, old)


def _locked_pending(request_id):
    request = CreditLimitRequest.objects.select_for_update().select_related("customer").get(pk=request_id)
    if request.status != CreditLimitRequest.Status.PENDING:
        raise CreditRequestError(f"This request was already {request.get_status_display().lower()}.")
    return request


def approve(*, request, user, amount=None, note=""):
    """Approve with the amount asked for, or another amount (`amount`)."""
    with transaction.atomic():
        req = _locked_pending(request.pk)
        customer = Customer.objects.select_for_update().get(pk=req.customer_id)
        limit = req.requested_limit if amount in (None, "") else _amount(amount, "approved credit limit")
        if limit > 0 and not customer.has_id_on_file:
            raise CreditRequestError("The customer has no ID on file; credit cannot be given.")
        req.status = CreditLimitRequest.Status.APPROVED
        req.approved_limit = limit
        req.decision_note = (note or "").strip()[:255]
        req.decided_by, req.decided_by_name, req.decided_at = user, _name(user), timezone.now()
        req.save()
        changed = "" if limit == req.requested_limit else f", asked {peso(req.requested_limit)}"
        _apply_limit(customer, limit, user, f"approved request from {req.requested_by_name or 'unknown'}{changed}")
    return req


def reject(*, request, user, note):
    note = (note or "").strip()
    if not note:
        raise CreditRequestError("Give the reason for rejecting the request.")
    with transaction.atomic():
        req = _locked_pending(request.pk)
        req.status = CreditLimitRequest.Status.REJECTED
        req.decision_note = note[:255]
        req.decided_by, req.decided_by_name, req.decided_at = user, _name(user), timezone.now()
        req.save()
        _log(req.customer, user, CustomerLog.Action.CREDIT_REQUEST,
             f"Credit limit request for {peso(req.requested_limit)} rejected: {note}")
    return req


def cancel(*, request, user):
    """The person who asked withdraws a pending request."""
    with transaction.atomic():
        req = _locked_pending(request.pk)
        if req.requested_by_id != getattr(user, "pk", None):
            raise CreditRequestError("Only the person who made the request can cancel it.")
        req.status = CreditLimitRequest.Status.CANCELLED
        req.decided_by, req.decided_by_name, req.decided_at = user, _name(user), timezone.now()
        req.save()
        _log(req.customer, user, CustomerLog.Action.CREDIT_REQUEST,
             f"Credit limit request for {peso(req.requested_limit)} cancelled")
    return req


def set_limit(*, customer, amount, user, note=""):
    """An approver sets a credit limit directly (raise, lower or remove)."""
    amount = _amount(amount)
    with transaction.atomic():
        locked = Customer.objects.select_for_update().get(pk=customer.pk)
        if pending_for(locked):
            raise CreditRequestError(f"{locked.name} has a request waiting; approve or reject it instead.")
        if amount == locked.credit_limit:
            raise CreditRequestError(f"The credit limit is already {peso(amount)}.")
        if amount > 0 and not locked.has_id_on_file:
            raise CreditRequestError("The customer has no ID on file; credit cannot be given.")
        note = (note or "").strip()
        _apply_limit(locked, amount, user, f"set directly{': ' + note if note else ''}")
    return locked
