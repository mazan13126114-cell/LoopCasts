from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from apps.accounts.models import Account
from apps.courses.models import Course
from apps.customers.models import Customer
from apps.orders.models import Order, Product

pytestmark = pytest.mark.django_db


# ------------------------------------------------------------------ import helpers

from apps.imports.importers.courses import parse_duration_minutes


def test_parse_duration_formats():
    assert parse_duration_minutes("1h20") == 80
    assert parse_duration_minutes("1h 20") == 80
    assert parse_duration_minutes("55 min") == 55
    assert parse_duration_minutes("55min") == 55
    assert parse_duration_minutes("1:45:00") == 105
    assert parse_duration_minutes("2h") == 120
    assert parse_duration_minutes(None) is None
    assert parse_duration_minutes("?") is None


# ------------------------------------------------------------------ public catalogue

def test_catalogue_loads_for_anonymous(client):
    Course.objects.create(title="Test", slug="test", status="live")
    resp = client.get(reverse("course_catalogue"))
    assert resp.status_code == 200
    assert b"Test" in resp.content


def test_catalogue_only_shows_live_courses(client):
    Course.objects.create(title="Live course", slug="live-c", status="live")
    Course.objects.create(title="Draft course", slug="draft-c", status="draft")
    resp = client.get(reverse("course_catalogue"))
    assert b"Live course" in resp.content
    assert b"Draft course" not in resp.content


# ------------------------------------------------------------------ customer area

def test_my_courses_redirects_anonymous(client):
    resp = client.get(reverse("my_courses"))
    assert resp.status_code == 302
    assert "/accounts/login/" in resp["Location"]


def _make_paid_customer(subscription_code="yearly"):
    User = get_user_model()
    u = User.objects.create_user(username="c@example.com", email="c@example.com", password="pw")
    cust = Customer.objects.create(email="c@example.com", user=u)
    product = Product.objects.get(code=subscription_code)
    from datetime import date
    Account.objects.create(
        customer=cust, product=product, active=True,
        start_date=date(2026, 1, 1), end_date=date(2027, 1, 1),
    )
    return u, cust


def test_subscription_customer_sees_all_live_courses(client):
    Course.objects.create(title="A course", slug="a-course", status="live")
    Course.objects.create(title="B draft", slug="b-draft", status="draft")
    user, _ = _make_paid_customer("yearly")
    client.force_login(user)
    resp = client.get(reverse("my_courses"))
    assert resp.status_code == 200
    assert b"A course" in resp.content
    assert b"B draft" not in resp.content


def test_single_course_customer_sees_only_their_course(client):
    c1 = Course.objects.create(title="Bought course", slug="bought", status="live")
    Course.objects.create(title="Other course", slug="other", status="live")
    User = get_user_model()
    u = User.objects.create_user(username="d@example.com", email="d@example.com", password="pw")
    cust = Customer.objects.create(email="d@example.com", user=u)
    product = Product.objects.get(code="single")
    Order.objects.create(
        customer=cust, product=product, course=c1,
        status="paid", source="web",
        order_date="2026-01-01", price_excl=Decimal("39.00"), total=Decimal("47.19"),
    )
    client.force_login(u)
    resp = client.get(reverse("my_courses"))
    assert resp.status_code == 200
    assert b"Bought course" in resp.content
    assert b"Other course" not in resp.content
