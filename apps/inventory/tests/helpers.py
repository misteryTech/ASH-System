import itertools
from decimal import Decimal

from apps.accounts.models import User
from apps.inventory.models import Category, Product, Supplier

_counter = itertools.count(1)


def make_user(role=User.Roles.INVENTORY, **extra):
    n = next(_counter)
    return User.objects.create_user(
        username=f"user{n}", email=f"user{n}@example.com", password="Test-pass-123!", role=role, **extra
    )


def make_product(cost_price="10.00", **extra):
    n = next(_counter)
    category, _ = Category.objects.get_or_create(name="Test Category", defaults={"normalized_name": "test category"})
    fields = {
        "sku": f"TEST-{n:05d}",
        "name": f"Test Product {n}",
        "category": category,
        "cost_price": Decimal(cost_price),
        "selling_price": Decimal("99.00"),
        **extra,
    }
    fields["normalized_name"] = fields["name"].lower()
    return Product.objects.create(**fields)


def make_supplier(name="Acme Parts"):
    return Supplier.objects.create(name=name, normalized_name=name.lower())
