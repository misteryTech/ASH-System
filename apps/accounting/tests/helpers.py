import datetime
from decimal import Decimal

from django.utils import timezone

from apps.accounting.models import Account, JournalEntry
from apps.accounts.models import User
from apps.inventory.stock_fifo import receive_stock
from apps.inventory.tests.helpers import make_product, make_supplier, make_user  # noqa: F401 (re-exported)

D = Decimal


def today():
    return timezone.localdate()


def acct(code):
    return Account.objects.get(code=code)


def stocked(qty=20, cost="40.00", price="100.00", days_ago=0, **extra):
    product = make_product(cost_price=cost, selling_price=D(price), **extra)
    receive_stock(
        product=product, quantity=qty, unit_cost=D(cost), date_received=today() - datetime.timedelta(days=days_ago),
        user=make_user(User.Roles.INVENTORY),
    )
    product.refresh_from_db()
    return product


def lines(entry):
    """{account code: (debit, credit)} summed per account."""
    result = {}
    for line in entry.lines.select_related("account"):
        d, c = result.get(line.account.code, (D("0"), D("0")))
        result[line.account.code] = (d + line.debit, c + line.credit)
    return result


def entry_for(source_type, source_id, purpose="main"):
    return JournalEntry.objects.get(source_type=source_type, source_id=source_id, purpose=purpose)


def last_month_day():
    return today().replace(day=1) - datetime.timedelta(days=1)
