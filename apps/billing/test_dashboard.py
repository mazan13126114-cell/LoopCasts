from datetime import date
from decimal import Decimal

import pytest
from django.urls import reverse

from apps.accounts.models import Account
from apps.billing.dashboard import collect
from apps.billing.models import Invoice
from apps.courses.models import Video
from apps.customers.models import Customer
from apps.marketing.models import NewsletterContact
from apps.orders.models import Product

pytestmark = pytest.mark.django_db
D = Decimal
TODAY = date(2026, 6, 30)


def inv(number, issue, total, status="open"):
    return Invoice.objects.create(number=number, issue_date=issue, amount_excl=D(total), vat=D("0"), total=D(total), status=status,
                                  customer_name_snapshot="Cust " + number)


def account(email, end, active=True, code="yearly"):
    c = Customer.objects.create(email=email)
    return Account.objects.create(customer=c, product=Product.objects.get(code=code), start_date=date(2025, 1, 1), end_date=end, active=active)


def test_dashboard_numbers():
    inv("2026-0001", date(2026, 6, 25), "100.00")             # open, recent
    inv("2026-0002", date(2026, 5, 1), "50.00")                # open, older than 30 days
    inv("2026-0004", date(2026, 5, 2), "20.00", status="paid")  # paid: not counted; 0003 is a gap
    inv("2026-0004", date(2026, 5, 3), "20.00", status="paid")  # duplicate
    inv("M26-01-001", date(2026, 1, 31), "15.00")              # monthly series: no gap/duplicate check, but counts as open
    account("a@example.com", date(2026, 7, 10))                # expires in 30 days
    account("b@example.com", date(2026, 7, 31))                # not yet (31 days)
    account("c@example.com", date(2026, 6, 1))                 # active past end date
    account("d@example.com", date(2026, 6, 1), active=False)   # inactive: ignored
    Video.objects.create(vimeo_id="1", title="Public one", privacy="anybody")
    Video.objects.create(vimeo_id="2", title="Private", privacy="disable")
    NewsletterContact.objects.create(email="u1@example.com", consent_status="unsubscribed", on_send_list=True)
    NewsletterContact.objects.create(email="u2@example.com", consent_status="unsubscribed", on_send_list=False)
    NewsletterContact.objects.create(email="k@example.com", consent_status="unknown", on_send_list=True)

    d = collect(TODAY)
    assert (d["open_count"], d["open_total"]) == (3, D("165.00"))
    assert (d["old_count"], d["old_total"]) == (2, D("65.00"))  # 2026-0002 and the January monthly invoice
    assert d["expiring_count"] == 1 and d["overdue_account_count"] == 1
    assert d["public_video_count"] == 1 and d["unsub_count"] == 1
    assert d["gaps"] == ["2026-0003"] and d["duplicates"] == ["2026-0004"]


def test_dashboard_is_staff_only_and_renders(client, admin_client):
    assert client.get(reverse("dashboard")).status_code == 302
    inv("2026-0002", date(2026, 5, 1), "50.00")
    resp = admin_client.get(reverse("dashboard") + "?as_of=2026-06-30")
    assert resp.status_code == 200
    assert b"Open longer than 30 days" in resp.content and b'class="highlight"' in resp.content
    assert admin_client.get(reverse("dashboard") + "?as_of=nonsense").status_code == 200


def test_new_web_orders_appear_in_dashboard_data():
    from apps.customers.models import Customer
    from apps.orders.models import Order, Product

    c = Customer.objects.create(email="web@example.com")
    p = Product.objects.get(code="yearly")
    Order.objects.create(
        customer=c, product=p, order_date=TODAY, country="BE",
        price_excl=D("149.00"), vat_rate=D("21.00"), vat_amount=D("31.29"),
        total=D("180.29"), status="pending", source="web",
    )
    d = collect(TODAY)
    assert d["new_web_order_count"] == 1
    assert d["new_web_orders"][0].customer.email == "web@example.com"


def test_no_new_orders_when_all_imported():
    from apps.customers.models import Customer
    from apps.orders.models import Order, Product

    c = Customer.objects.create(email="imp@example.com")
    p = Product.objects.get(code="monthly")
    Order.objects.create(
        customer=c, product=p, order_date=TODAY, country="BE",
        price_excl=D("15.00"), vat_rate=D("21.00"), vat_amount=D("3.15"),
        total=D("18.15"), status="pending", source="import",
        legacy_reference="orders2026:99",
    )
    d = collect(TODAY)
    assert d["new_web_order_count"] == 0
