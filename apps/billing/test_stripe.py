from types import SimpleNamespace
from unittest.mock import patch

import pytest
from django.urls import reverse

from apps.accounts.models import Account
from apps.billing.models import Invoice, Payment
from apps.billing.payment_link import payment_token
from apps.orders.models import Product

pytestmark = pytest.mark.django_db


class FakeStripe:
    """Stands in for Stripe's API: remembers checkout sessions; the test decides whether they are paid."""

    def __init__(self):
        self.store = {}
        self.v1 = SimpleNamespace(checkout=SimpleNamespace(sessions=self))

    def create(self, params):
        sid = f"cs_test_{len(self.store) + 1}"
        self.store[sid] = SimpleNamespace(
            id=sid, status="open", payment_status="unpaid", url=f"https://checkout.stripe.com/c/pay/{sid}",
            amount_total=params["line_items"][0]["price_data"]["unit_amount"], metadata=dict(params["metadata"]), params=params)
        return self.store[sid]

    def retrieve(self, sid):
        return self.store[sid]

    def pay(self, sid):
        self.store[sid].status, self.store[sid].payment_status = "complete", "paid"


@pytest.fixture
def stripe_fake(settings):
    settings.STRIPE_SECRET_KEY = "sk_test_fake"
    settings.N8N_INVOICE_WEBHOOK = settings.N8N_PAYMENT_WEBHOOK = ""
    fake = FakeStripe()
    with patch("apps.billing.stripe_pay._client", return_value=fake):
        yield fake


def make_invoice(client):
    client.post(reverse("order_form"), {
        "name": "Stri Pe", "email": "st@example.com", "product": Product.objects.get(code="yearly").pk,
        "customer_type": "private", "address": "Street 1", "country": "BE",
    })
    inv = Invoice.objects.get()
    return inv, reverse("invoice_pay", args=[payment_token(inv)])


def test_pay_button_sends_customer_to_stripe(client, stripe_fake):
    inv, url = make_invoice(client)
    assert b"by card" in client.get(url).content
    resp = client.post(url)
    assert resp.status_code == 302 and resp.url.startswith("https://checkout.stripe.com/")
    p = stripe_fake.store["cs_test_1"].params
    assert p["line_items"][0]["price_data"]["unit_amount"] == 18029 and p["success_url"].endswith("?return=1")
    assert p["customer_email"] == "st@example.com"
    client.post(url)  # clicking twice reuses the open checkout
    assert len(stripe_fake.store) == 1


def test_return_after_paid_activates_account_once(client, stripe_fake):
    inv, url = make_invoice(client)
    client.post(url)
    stripe_fake.pay("cs_test_1")
    assert b"Payment confirmed" in client.get(url + "?return=1").content
    inv.refresh_from_db()
    assert inv.status == "paid" and Account.objects.get(customer=inv.customer).active
    p = Payment.objects.get(matched_invoice=inv)
    assert (p.match_method, p.amount, p.imported_from) == ("stripe", inv.total, "Stripe cs_test_1")
    client.get(url + "?return=1")  # reloading the page pays nothing twice
    assert Payment.objects.filter(matched_invoice=inv).count() == 1


def test_back_without_paying_leaves_invoice_open(client, stripe_fake):
    inv, url = make_invoice(client)
    client.post(url)
    assert b"not completed" in client.get(url + "?return=1").content
    inv.refresh_from_db()
    assert inv.status == "open" and not Account.objects.exists()


def test_browser_cannot_fake_a_payment(client, stripe_fake):
    inv, url = make_invoice(client)
    client.get(url + "?return=1&payment_status=paid")  # no checkout started: nothing happens
    client.post(url)
    client.get(url + "?return=1&payment_status=paid")  # Stripe still says unpaid
    inv.refresh_from_db()
    assert inv.status == "open"


def test_session_for_another_invoice_is_refused(client, stripe_fake):
    inv, url = make_invoice(client)
    client.post(url)
    stripe_fake.pay("cs_test_1")
    stripe_fake.store["cs_test_1"].metadata["invoice_id"] = str(inv.pk + 999)
    client.get(url + "?return=1")
    inv.refresh_from_db()
    assert inv.status == "open"


def test_stripe_down_shows_message(client, settings):
    settings.STRIPE_SECRET_KEY = "sk_test_fake"
    inv, url = make_invoice(client)
    with patch("apps.billing.stripe_pay._client", side_effect=ConnectionError):
        resp = client.post(url)
    assert resp.status_code == 200 and b"could not be opened" in resp.content


import hashlib  # noqa: E402
import hmac  # noqa: E402
import json  # noqa: E402
import time  # noqa: E402

SECRET = "whsec_test"


def send_webhook(client, session_id, invoice_id, secret=SECRET, kind="checkout.session.completed"):
    body = json.dumps({"id": "evt_1", "object": "event", "type": kind,
                       "data": {"object": {"id": session_id, "object": "checkout.session", "metadata": {"invoice_id": str(invoice_id)}}}})
    t = int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.{body}".encode(), hashlib.sha256).hexdigest()
    return client.post(reverse("stripe_webhook"), body, content_type="application/json", HTTP_STRIPE_SIGNATURE=f"t={t},v1={sig}")


def test_webhook_pays_without_the_customer_coming_back(client, stripe_fake, settings):
    settings.STRIPE_WEBHOOK_SECRET = SECRET
    inv, url = make_invoice(client)
    client.post(url)
    stripe_fake.pay("cs_test_1")
    assert send_webhook(client, "cs_test_1", inv.pk).status_code == 200
    inv.refresh_from_db()
    assert inv.status == "paid" and Account.objects.get(customer=inv.customer).active
    send_webhook(client, "cs_test_1", inv.pk)          # Stripe retries the same event
    client.get(url + "?return=1")                       # and the customer comes back too
    assert Payment.objects.filter(matched_invoice=inv).count() == 1


def test_webhook_with_bad_signature_is_refused(client, stripe_fake, settings):
    settings.STRIPE_WEBHOOK_SECRET = SECRET
    inv, url = make_invoice(client)
    client.post(url)
    stripe_fake.pay("cs_test_1")
    assert send_webhook(client, "cs_test_1", inv.pk, secret="whsec_wrong").status_code == 400
    inv.refresh_from_db()
    assert inv.status == "open"


def test_webhook_for_unpaid_session_changes_nothing(client, stripe_fake, settings):
    settings.STRIPE_WEBHOOK_SECRET = SECRET
    inv, url = make_invoice(client)
    client.post(url)
    send_webhook(client, "cs_test_1", inv.pk)  # a forged "completed" event: Stripe itself still says unpaid
    inv.refresh_from_db()
    assert inv.status == "open"


def test_webhook_off_without_secret(client, settings):
    settings.STRIPE_WEBHOOK_SECRET = ""
    assert client.post(reverse("stripe_webhook"), "{}", content_type="application/json").status_code == 503


def test_second_confirmation_of_same_invoice_is_refused(client, settings):
    from apps.billing.services import InvoiceError, mark_invoice_paid
    settings.STRIPE_SECRET_KEY = ""
    inv, _ = make_invoice(client)
    stale = Invoice.objects.get(pk=inv.pk)  # a second request that read the invoice while it was still open
    mark_invoice_paid(inv, notify=False)
    with pytest.raises(InvoiceError):
        mark_invoice_paid(stale, notify=False)
    assert Account.objects.filter(customer=inv.customer).count() == 1
