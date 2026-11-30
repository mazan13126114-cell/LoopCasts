from datetime import date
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


# ------------------------------------------------------------------ 4a public order form

from django.urls import reverse  # noqa: E402

from apps.billing.vat_number import check_vat_format, vies_check  # noqa: E402
from apps.courses.models import Course  # noqa: E402


def post_order(client, **overrides):
    data = {
        "name": "Test Person", "email": "Test@Example.com", "product": Product.objects.get(code="yearly").pk,
        "customer_type": "private", "address": "Some street 1, Town", "country": "BE",
    }
    data.update(overrides)
    return client.post(reverse("order_form"), data)


@pytest.mark.django_db
def test_order_form_page_renders(client):
    resp = client.get(reverse("order_form"))
    assert resp.status_code == 200 and b"Place order" in resp.content


@pytest.mark.django_db
def test_belgian_private_person_pays_21_percent(client):
    resp = post_order(client)
    assert resp.status_code == 302 and resp.url == reverse("order_confirmation")
    o = Order.objects.get()
    assert (o.vat_rate, o.vat_amount, o.total, o.reverse_charge, o.status, o.source) == (
        Decimal("21.00"), Decimal("31.29"), Decimal("180.29"), False, "invoiced", "web")
    assert o.customer.email == "test@example.com"
    page = client.get(reverse("order_confirmation"))
    assert b"180.29" in page.content and b"31.29" in page.content


@pytest.mark.django_db
def test_eu_company_with_vat_number_gets_reverse_charge(client):
    resp = post_order(client, customer_type="company", company="Acme BV", country="NL", vat_number="NL 1234.56.789 B01")
    assert resp.status_code == 302
    o = Order.objects.get()
    assert (o.vat_amount, o.total, o.reverse_charge) == (Decimal("0.00"), Decimal("149.00"), True)
    assert o.customer.vat_number == "NL123456789B01"
    assert b"reverse charged" in client.get(reverse("order_confirmation")).content


@pytest.mark.django_db
def test_non_eu_customer_pays_no_vat(client):
    post_order(client, country="US")
    o = Order.objects.get()
    assert (o.vat_amount, o.total, o.reverse_charge) == (Decimal("0.00"), Decimal("149.00"), False)


@pytest.mark.django_db
def test_eu_company_without_vat_number_pays_vat_and_invalid_vat_is_rejected(client):
    post_order(client, customer_type="company", company="NoVat GmbH", country="DE")
    assert Order.objects.get().vat_amount == Decimal("31.29")
    resp = post_order(client, email="b@example.com", customer_type="company", company="Bad BV", country="NL", vat_number="NL12345")
    assert resp.status_code == 200 and b"valid NL VAT number" in resp.content
    assert Order.objects.count() == 1  # nothing saved for the invalid form


@pytest.mark.django_db
def test_company_needs_a_name_single_needs_a_course_and_discount_is_checked(client):
    from datetime import date as _date
    from unittest.mock import patch
    assert b"company name" in post_order(client, customer_type="company").content
    single = Product.objects.get(code="single").pk
    assert b"choose the course" in post_order(client, product=single).content
    course = Course.objects.create(title="Intro", slug="intro", status="live")
    # BLACKFRIDAY now has valid dates 2025-11-24..2025-12-01; use a date inside that window
    with patch("apps.orders.forms.timezone.localdate", return_value=_date(2025, 11, 25)):
        post_order(client, product=single, course=course.pk, discount_code="blackfriday")
    o = Order.objects.get()
    assert o.course == course and o.discount_code == "BLACKFRIDAY"
    assert (o.price_excl, o.vat_amount, o.total) == (Decimal("27.30"), Decimal("5.73"), Decimal("33.03"))
    assert b"not valid" in post_order(client, discount_code="NOPE").content


@pytest.mark.django_db
def test_existing_customer_details_are_not_overwritten_by_the_form(client):
    Customer.objects.create(email="test@example.com", name="Real Name", country="BE")
    post_order(client, name="Someone Else")
    assert Customer.objects.get().name == "Real Name"


@pytest.mark.django_db
def test_confirmation_is_only_for_the_person_who_ordered(client):
    assert client.get(reverse("order_confirmation")).status_code == 302


def test_vat_number_format_and_vies_placeholder():
    assert check_vat_format("BE", "BE 0123.456.789")[0]
    assert check_vat_format("GR", "EL123456789")[0]
    assert not check_vat_format("FR", "DE123456789")[0]
    assert not check_vat_format("US", "123")[0]
    assert vies_check("BE0123456789") is None  # placeholder: never claims a number is verified


# ------------------------------------------------------------------ 6a discounts come from the table

from apps.orders.models import Discount  # noqa: E402


@pytest.mark.django_db
def test_discount_code_from_the_table_is_applied_and_its_rules_are_enforced(client):
    yearly = Product.objects.get(code="yearly")
    monthly = Product.objects.get(code="monthly")
    d = Discount.objects.create(code="spring20", percentage=Decimal("20"), valid_from=date(2020, 1, 1), valid_to=date(2099, 1, 1))
    d.products.add(yearly)
    post_order(client, discount_code="Spring20")
    o = Order.objects.get()
    assert (o.discount_code, o.price_excl, o.vat_amount, o.total) == ("SPRING20", Decimal("119.20"), Decimal("25.03"), Decimal("144.23"))

    assert b"not valid for the chosen product" in post_order(client, email="x@example.com", product=monthly.pk, discount_code="SPRING20").content
    d.valid_to = date(2020, 12, 31)
    d.save()
    assert b"has expired" in post_order(client, email="y@example.com", discount_code="SPRING20").content
    d.valid_to, d.valid_from = None, date(2099, 1, 1)
    d.save()
    assert b"valid from" in post_order(client, email="y@example.com", discount_code="SPRING20").content
    d.valid_from, d.active = None, False
    d.save()
    assert b"not valid" in post_order(client, email="y@example.com", discount_code="SPRING20").content
    assert Order.objects.count() == 1


@pytest.mark.django_db
def test_seeded_discounts_step7a():
    from datetime import date as _date
    bf = Discount.objects.get(code="BLACKFRIDAY")
    assert bf.percentage == Decimal("30.00") and bf.active
    assert bf.valid_from == _date(2025, 11, 24) and bf.valid_to == _date(2025, 12, 1)
    assert "BF" in [a.strip().upper() for a in bf.aliases.split(",")]
    # applies to all 4 products
    assert bf.products.count() == 4

    summer = Discount.objects.get(code="SUMMER26")
    assert summer.active and summer.percentage == Decimal("20.00")
    assert summer.valid_from == _date(2026, 6, 25) and summer.valid_to == _date(2026, 7, 15)
    assert summer.products.filter(code="yearly").exists()
    assert summer.products.count() == 1

    student = Discount.objects.get(code="STUDENT")
    assert not student.active and "OPEN POLICY QUESTION" in student.notes


@pytest.mark.django_db
def test_blackfriday_inside_outside_dates_and_wrong_product(client):
    from datetime import date as _date
    from unittest.mock import patch
    bf = Discount.objects.get(code="BLACKFRIDAY")
    yearly = Product.objects.get(code="yearly")

    # inside dates: should work (patch localdate to 2025-11-25)
    with patch("apps.orders.forms.timezone.localdate", return_value=_date(2025, 11, 25)):
        resp = post_order(client, discount_code="BLACKFRIDAY")
    assert resp.status_code == 302
    o = Order.objects.get()
    assert o.discount_code == "BLACKFRIDAY" and o.discount_percentage == Decimal("30.00")
    assert o.discount_amount == (Decimal("149.00") - o.price_excl)
    Order.objects.all().delete()

    # outside dates (before)
    with patch("apps.orders.forms.timezone.localdate", return_value=_date(2025, 11, 1)):
        resp = post_order(client, discount_code="BLACKFRIDAY")
    assert b"valid from" in resp.content

    # outside dates (after)
    with patch("apps.orders.forms.timezone.localdate", return_value=_date(2025, 12, 5)):
        resp = post_order(client, discount_code="BLACKFRIDAY")
    assert b"expired" in resp.content


@pytest.mark.django_db
def test_summer26_inside_outside_dates_and_wrong_product(client):
    from datetime import date as _date
    from unittest.mock import patch
    summer = Discount.objects.get(code="SUMMER26")
    yearly = Product.objects.get(code="yearly")
    monthly = Product.objects.get(code="monthly")

    # inside dates, correct product (yearly)
    with patch("apps.orders.forms.timezone.localdate", return_value=_date(2026, 7, 1)):
        resp = post_order(client, discount_code="SUMMER26")
    assert resp.status_code == 302
    o = Order.objects.get()
    assert o.discount_code == "SUMMER26" and o.discount_percentage == Decimal("20.00")
    Order.objects.all().delete()

    # wrong product (monthly)
    with patch("apps.orders.forms.timezone.localdate", return_value=_date(2026, 7, 1)):
        resp = post_order(client, email="x@example.com", product=monthly.pk, discount_code="SUMMER26")
    assert b"not valid for the chosen product" in resp.content

    # outside dates
    with patch("apps.orders.forms.timezone.localdate", return_value=_date(2026, 8, 1)):
        resp = post_order(client, email="y@example.com", discount_code="SUMMER26")
    assert b"expired" in resp.content


@pytest.mark.django_db
def test_student_discount_is_inactive(client):
    resp = post_order(client, discount_code="STUDENT")
    assert b"not valid" in resp.content
    assert Order.objects.count() == 0


@pytest.mark.django_db
def test_discount_amount_and_percentage_recorded_on_order(client):
    from datetime import date as _date
    from unittest.mock import patch
    with patch("apps.orders.forms.timezone.localdate", return_value=_date(2026, 7, 1)):
        resp = post_order(client, discount_code="SUMMER26")
    assert resp.status_code == 302
    o = Order.objects.get()
    assert o.discount_code == "SUMMER26"
    assert o.discount_percentage == Decimal("20.00")
    # 149 * 0.80 = 119.20; discount_amount = 149 - 119.20 = 29.80
    assert o.discount_amount == Decimal("29.80")
    assert o.price_excl == Decimal("119.20")


# ------------------------------------------------------------------ access control

from django.contrib.auth import get_user_model  # noqa: E402


def _make_customer_user(email="cust@example.com"):
    User = get_user_model()
    u = User.objects.create_user(username=email, email=email, password="pw", is_staff=False)
    return u


STAFF_URLS = ["/dashboard/", "/bank/upload/", "/imports/fix/"]
# "/" is a redirect to /order/; test the actual public pages instead
PUBLIC_URLS = ["/order/", "/about/", "/health/"]


@pytest.mark.django_db
def test_staff_pages_redirect_anonymous(client):
    """An anonymous client must be redirected to login for every staff page."""
    for url in STAFF_URLS:
        resp = client.get(url)
        assert resp.status_code == 302, f"{url} returned {resp.status_code} for anonymous user (expected 302)"
        assert "/login" in resp["Location"] or "/admin/login" in resp["Location"], (
            f"{url} redirected to unexpected location: {resp['Location']}"
        )


@pytest.mark.django_db
def test_staff_pages_refuse_customer_users(client):
    """A logged-in non-staff customer must NOT see staff pages (redirected to login)."""
    user = _make_customer_user()
    client.force_login(user)
    for url in STAFF_URLS:
        resp = client.get(url)
        assert resp.status_code == 302, f"{url} returned {resp.status_code} for customer user (expected redirect)"


@pytest.mark.django_db
def test_public_pages_accessible_to_anonymous(client):
    """Public pages must load without login."""
    for url in PUBLIC_URLS:
        resp = client.get(url)
        assert resp.status_code == 200, f"{url} returned {resp.status_code} for anonymous user"


@pytest.mark.django_db
def test_staff_nav_hidden_from_anonymous(client):
    """The nav bar must not render staff links for an anonymous visitor."""
    resp = client.get("/order/")
    assert b"/dashboard/" not in resp.content
    assert b"/bank/upload/" not in resp.content


@pytest.mark.django_db
def test_staff_nav_shown_to_staff(admin_client):
    """The nav bar must render staff links for a logged-in staff user."""
    resp = admin_client.get("/order/")
    assert b"/dashboard/" in resp.content


# ------------------------------------------------------------------ new web orders on dashboard

@pytest.mark.django_db
def test_web_order_appears_on_dashboard(admin_client):
    """After placing a web order it must show up in the dashboard 'new orders' section."""
    resp = post_order(admin_client)
    assert resp.status_code == 302, "Order form did not redirect after submission"

    from apps.orders.models import Order
    order = Order.objects.get(source="web")
    assert order.status == "invoiced"

    dash = admin_client.get(reverse("dashboard"))
    assert dash.status_code == 200
    assert b"pending" in dash.content.lower() or str(order.pk).encode() in dash.content, (
        "New pending order not visible on dashboard"
    )


@pytest.mark.django_db
def test_web_order_saves_customer_and_order(client):
    """Submitting the order form creates one Customer and one Order."""
    from apps.customers.models import Customer
    from apps.orders.models import Order

    assert Customer.objects.count() == 0
    assert Order.objects.count() == 0

    resp = post_order(client, email="new@example.com", name="New Person")
    assert resp.status_code == 302

    assert Customer.objects.filter(email="new@example.com").count() == 1
    assert Order.objects.filter(source="web", status="invoiced").count() == 1
