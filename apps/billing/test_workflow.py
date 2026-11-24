import re
from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.urls import reverse

from apps.accounts.models import Account
from apps.billing.models import Invoice
from apps.billing.reference import reference_for_invoice
from apps.billing.services import InvoiceError, create_invoice, mark_invoice_paid
from apps.customers.models import Customer
from apps.orders.models import Order, Product

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


def make_order(email="buyer@example.com", code="yearly", country="BE", vat=Decimal("31.29"), total=Decimal("180.29"), price=Decimal("149.00")):
    c, _ = Customer.objects.get_or_create(email=email, defaults={"name": "Buyer", "address": "Street 1\n9000 Gent", "country": country})
    return Order.objects.create(customer=c, product=Product.objects.get(code=code), order_date=date(2026, 7, 1), country=country,
                                price_excl=price, vat_rate=Decimal("21.00"), vat_amount=vat, total=total, status="pending", source="web")


def test_create_invoice_numbers_pdf_and_status():
    o1, o2 = make_order(), make_order(email="b2@example.com")
    i1, i2 = create_invoice(o1, today=date(2026, 7, 1)), create_invoice(o2, today=date(2026, 7, 2))
    assert (i1.number, i2.number) == ("2026-0001", "2026-0002")
    assert (i1.total, i1.vat, i1.status) == (Decimal("180.29"), Decimal("31.29"), "open")
    i1.pdf.open("rb")
    assert i1.pdf.read(5) == b"%PDF-"
    o1.refresh_from_db()
    assert (o1.status, o1.invoice_nr) == ("invoiced", "2026-0001")
    assert reference_for_invoice(i1.number) == "+++002/0260/00196+++"


def test_cannot_invoice_twice():
    o = make_order()
    create_invoice(o)
    with pytest.raises(InvoiceError):
        create_invoice(o)


def test_mark_paid_activates_account_and_sends_one_time_link(client):
    o = make_order()
    inv = create_invoice(o, today=date(2026, 7, 1))
    inv, account = mark_invoice_paid(inv, paid_date=date(2026, 7, 5))
    assert inv.status == "paid" and inv.paid_date == date(2026, 7, 5)
    o.refresh_from_db()
    assert o.status == "paid"
    assert (account.active, account.start_date, account.end_date, account.must_reset_password) == (True, date(2026, 7, 5), date(2027, 7, 5), True)
    assert len(mail.outbox) == 1
    link = re.search(r"http://\S+/accounts/set-password/\S+", mail.outbox[0].body).group(0).rstrip("/") + "/"
    path = link.replace("http://127.0.0.1:8000", "")
    resp = client.get(path, follow=True)
    assert resp.status_code == 200 and b"Set your password" in resp.content
    resp = client.post(resp.redirect_chain[-1][0], {"new_password1": "a-Long-Pass-Word-93", "new_password2": "a-Long-Pass-Word-93"})
    assert resp.status_code == 302
    user = get_user_model().objects.get(email="buyer@example.com")
    assert user.check_password("a-Long-Pass-Word-93")
    assert b"no longer works" in client.get(path, follow=True).content  # the link works only once


def test_monthly_and_team_periods_and_renewal_extends():
    from apps.accounts.services import activate_account
    m = make_order(code="monthly")
    a1 = activate_account(m, start=date(2026, 1, 31), notify=False)
    assert a1.end_date == date(2026, 2, 28)
    t = make_order(email="team@example.com", code="team")
    assert activate_account(t, start=date(2026, 1, 1), notify=False).end_date == date(2027, 1, 1)
    a2 = activate_account(m, start=date(2026, 2, 10), notify=False)  # renewal while still active
    assert a2.pk == a1.pk and a2.end_date == date(2026, 3, 28) and Account.objects.filter(customer=m.customer).count() == 1


def test_payment_without_vat_is_paid_wrong_amount():
    inv = create_invoice(make_order())
    inv, _ = mark_invoice_paid(inv, amount=Decimal("149.00"), notify=False)
    assert inv.status == "paid_wrong_amount"


def test_cannot_pay_twice():
    inv = create_invoice(make_order())
    mark_invoice_paid(inv, notify=False)
    with pytest.raises(InvoiceError):
        mark_invoice_paid(inv, notify=False)


def test_admin_actions_create_invoice_then_mark_paid(admin_client):
    o = make_order()
    url = reverse("admin:orders_order_changelist")
    resp = admin_client.post(url, {"action": "action_create_invoice", "_selected_action": [o.pk]}, follow=True)
    assert b"invoice 2026-" in resp.content and Invoice.objects.count() == 1
    resp = admin_client.post(url, {"action": "action_mark_paid", "_selected_action": [o.pk]}, follow=True)
    assert b"marked as paid" in resp.content
    assert Account.objects.get().active and Invoice.objects.get().status == "paid"
    # a pending order without invoice cannot be marked as paid
    o2 = make_order(email="x@example.com")
    resp = admin_client.post(url, {"action": "action_mark_paid", "_selected_action": [o2.pk]}, follow=True)
    assert b"Create the invoice first" in resp.content
