from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction

from apps.customers.models import Customer
from apps.orders.models import Order, Product

pytestmark = pytest.mark.django_db


def test_products_are_seeded():
    prices = {p.code: (p.price_excl, p.seats) for p in Product.objects.all()}
    assert prices == {
        "monthly": (Decimal("15.00"), 1),
        "yearly": (Decimal("149.00"), 1),
        "team": (Decimal("599.00"), 5),
        "single": (Decimal("39.00"), 1),
    }


def test_customer_email_is_lowercased_and_unique():
    Customer.objects.create(email="  Test@Example.COM ")
    assert Customer.objects.get().email == "test@example.com"
    with pytest.raises(IntegrityError), transaction.atomic():
        Customer.objects.create(email="test@example.com")


def test_order_legacy_reference_unique_only_when_filled():
    c = Customer.objects.create(email="a@example.com")
    p = Product.objects.get(code="yearly")
    kw = dict(customer=c, product=p, order_date="2026-01-05", price_excl=Decimal("149.00"), total=Decimal("180.29"))
    Order.objects.create(**kw)
    Order.objects.create(**kw)  # two blank references are fine
    Order.objects.create(legacy_reference="x1", **kw)
    with pytest.raises(IntegrityError), transaction.atomic():
        Order.objects.create(legacy_reference="x1", **kw)
