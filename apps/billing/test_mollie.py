from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.urls import reverse

from apps.accounts.models import Account
from apps.billing.models import Invoice, Payment
from apps.billing.payment_link import payment_token
from apps.orders.models import Product

pytestmark = pytest.mark.django_db


class FakeMollie:
    """Stands in for Mollie's API: remembers created payments, and the test decides their status."""

    def __init__(self):
        self.store = {}
        self.payments = self

    def create(self, data):
        pid = f"tr_test{len(self.store) + 1}"
        self.store[pid] = SimpleNamespace(id=pid, status="open", checkout_url=f"https://www.mollie.com/checkout/{pid}",
                                          amount=data["amount"], metadata=data["metadata"], redirect=data["redirectUrl"])
        return self.store[pid]

    def get(self, pid):
        return self.store[pid]


@pytest.fixture
def mollie(settings):
    settings.MOLLIE_API_KEY = "test_fake"
    settings.N8N_INVOICE_WEBHOOK = settings.N8N_PAYMENT_WEBHOOK = ""
    fake = FakeMollie()
    with patch("apps.billing.mollie_pay._client", return_value=fake):
        yield fake


def make_invoice(client):
    client.post(reverse("order_form"), {
        "name": "Mo Llie", "email": "mo@example.com", "product": Product.objects.get(code="yearly").pk,
        "customer_type": "private", "address": "Street 1", "country": "BE",
    })
    return Invoice.objects.get()


def test_pay_button_sends_customer_to_mollie(client, mollie):
    inv = make_invoice(client)
    url = reverse("invoice_pay", args=[payment_token(inv)])
    assert b"with Mollie" in client.get(url).content
    resp = client.post(url)
    assert resp.status_code == 302 and resp.url.startswith("https://www.mollie.com/checkout/")
    p = mollie.store[Invoice.objects.get().mollie_payment_id]
    assert p.amount == {"currency": "EUR", "value": "180.29"} and p.redirect.endswith("?return=1")
    client.post(url)  # clicking twice reuses the open Mollie payment
    assert len(mollie.store) == 1


def test_return_after_paid_activates_account_once(client, mollie):
    inv = make_invoice(client)
    url = reverse("invoice_pay", args=[payment_token(inv)])
    client.post(url)
    mollie.store["tr_test1"].status = "paid"
    resp = client.get(url + "?return=1")
    assert b"Payment confirmed" in resp.content
    inv.refresh_from_db()
    assert inv.status == "paid" and Account.objects.get(customer=inv.customer).active
    assert Payment.objects.get(matched_invoice=inv).match_method == "mollie"
    client.get(url + "?return=1")  # reloading the page pays nothing twice
    assert Payment.objects.filter(matched_invoice=inv).count() == 1


def test_canceled_payment_leaves_invoice_open(client, mollie):
    inv = make_invoice(client)
    url = reverse("invoice_pay", args=[payment_token(inv)])
    client.post(url)
    mollie.store["tr_test1"].status = "canceled"
    resp = client.get(url + "?return=1")
    assert b"not completed (canceled)" in resp.content
    inv.refresh_from_db()
    assert inv.status == "open" and not Account.objects.exists()


def test_browser_cannot_fake_a_payment(client, mollie):
    inv = make_invoice(client)
    url = reverse("invoice_pay", args=[payment_token(inv)])
    client.get(url + "?return=1&status=paid")  # no Mollie payment started: nothing happens
    client.post(url)
    client.get(url + "?return=1")  # Mollie still says open
    inv.refresh_from_db()
    assert inv.status == "open"


def test_mollie_payment_for_another_invoice_is_refused(client, mollie):
    inv = make_invoice(client)
    url = reverse("invoice_pay", args=[payment_token(inv)])
    client.post(url)
    mollie.store["tr_test1"].status = "paid"
    mollie.store["tr_test1"].metadata = {"invoice_id": inv.pk + 999}
    client.get(url + "?return=1")
    inv.refresh_from_db()
    assert inv.status == "open"


def test_mollie_down_shows_message(client, settings):
    settings.MOLLIE_API_KEY = "test_fake"
    inv = make_invoice(client)
    with patch("apps.billing.mollie_pay._client", side_effect=ConnectionError):
        resp = client.post(reverse("invoice_pay", args=[payment_token(inv)]))
    assert resp.status_code == 200 and b"could not be opened" in resp.content
