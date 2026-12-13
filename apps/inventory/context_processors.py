from django.utils import timezone
from django.utils.functional import cached_property

from apps.accounts.permissions import Permission, has_full_access, user_can

SESSION_KEY = "low_stock_prompt_shown_on"
PROMPT_LIMIT = 10


class LowStockPrompt:
    """The once-a-day Low Stock pop-up for Inventory users. Nothing is
    queried until the page template reads it, and it counts as shown only
    when it actually has products to show."""

    def __init__(self, request):
        self.request = request

    @cached_property
    def rows(self):
        from .low_stock import low_stock_rows

        return low_stock_rows(limit=PROMPT_LIMIT)

    @cached_property
    def total(self):
        from .low_stock import low_stock_count

        count = low_stock_count()
        if count:
            self.request.session[SESSION_KEY] = timezone.localdate().isoformat()
        return count

    @property
    def more(self):
        return max(self.total - len(self.rows), 0)


class LowStockBadge:
    @cached_property
    def count(self):
        from .low_stock import low_stock_count

        return low_stock_count()


def _wants_prompt(request, user):
    if has_full_access(user) or not user_can(user, Permission.INVENTORY_MANAGE, request):
        return False
    if request.method != "GET" or request.headers.get("x-requested-with") == "XMLHttpRequest":
        return False
    return request.session.get(SESSION_KEY) != timezone.localdate().isoformat()


def low_stock(request):
    """`low_stock_prompt` (Inventory users, first page of the day) and
    `low_stock_badge.count` for the sidebar."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    context = {}
    if user_can(user, Permission.PRODUCTS_VIEW, request):
        context["low_stock_badge"] = LowStockBadge()
    if _wants_prompt(request, user):
        context["low_stock_prompt"] = LowStockPrompt(request)
    return context
