from unittest.mock import patch

import pytest
from django.core.files.storage import default_storage
from django.urls import reverse

from apps.accounts.models import Account
from apps.billing.models import Invoice, Payment
from apps.billing.payment_link import payment_token
from apps.orders.models import Product

pytestmark = pytest.mark.django_db

WEBHOOKS = {"N8N_INVOICE_WEBHOOK": "http://n8n.test/invoice", "N8N_PAYMENT_WEBHOOK": "http://n8n.test/payment"}


def place_order(client, email="pay@example.com"):
    return client.post(reverse("order_form"), {
        "name": "Pay Person", "email": email, "product": Product.objects.get(code="yearly").pk,
        "customer_type": "private", "address": "Street 1", "country": "BE",
    })


def test_order_creates_invoice_and_calls_invoice_webhook(client, settings, django_capture_on_commit_callbacks):
    settings.N8N_INVOICE_WEBHOOK, settings.N8N_PAYMENT_WEBHOOK = WEBHOOKS["N8N_INVOICE_WEBHOOK"], WEBHOOKS["N8N_PAYMENT_WEBHOOK"]
    with patch("apps.billing.notify.post_webhook") as hook, django_capture_on_commit_callbacks(execute=True):
        place_order(client)
    inv = Invoice.objects.get()
    assert inv.status == "open" and inv.pdf
    url, payload = hook.call_args.args
    assert url == "http://n8n.test/invoice"
    assert payload["invoice_number"] == inv.number and payload["customer_email"] == "pay@example.com"
    assert "/order/pay/" in payload["payment_url"] and payload["payment_reference"].startswith("+++")
    assert b"Go to payment" in client.get(reverse("order_confirmation")).content


def test_bad_token_is_404(client):
    assert client.get(reverse("invoice_pay", args=["forged-token"])).status_code == 404


def test_pay_button_marks_paid_activates_account_and_sends_receipt(client, settings, django_capture_on_commit_callbacks):
    settings.N8N_INVOICE_WEBHOOK, settings.N8N_PAYMENT_WEBHOOK = WEBHOOKS["N8N_INVOICE_WEBHOOK"], WEBHOOKS["N8N_PAYMENT_WEBHOOK"]
    with patch("apps.billing.notify.post_webhook"):
        place_order(client)
    inv = Invoice.objects.get()
    url = reverse("invoice_pay", args=[payment_token(inv)])
    assert b"Pay" in client.get(url).content
    with patch("apps.billing.notify.post_webhook") as hook, django_capture_on_commit_callbacks(execute=True):
        resp = client.post(url)
    assert b"Payment confirmed" in resp.content
    inv.refresh_from_db()
    assert inv.status == "paid"
    assert Account.objects.get(customer=inv.customer).active
    hook_url, payload = hook.call_args.args
    assert hook_url == "http://n8n.test/payment"
    assert "/accounts/set-password/" in payload["set_password_url"]
    assert payload["receipt_url"].endswith(f"receipts/{inv.number}.pdf")
    assert default_storage.exists(f"receipts/{inv.number}.pdf")
    # paying twice does nothing
    resp = client.post(url)
    assert b"already" in resp.content and Account.objects.filter(customer=inv.customer).count() == 1


def test_without_n8n_the_page_shows_the_password_link(client, settings):
    settings.N8N_INVOICE_WEBHOOK = settings.N8N_PAYMENT_WEBHOOK = ""
    place_order(client)
    inv = Invoice.objects.get()
    resp = client.post(reverse("invoice_pay", args=[payment_token(inv)]))
    assert b"/accounts/set-password/" in resp.content


def test_pay_button_records_a_payment(client, settings):
    settings.N8N_INVOICE_WEBHOOK = settings.N8N_PAYMENT_WEBHOOK = ""
    place_order(client)
    inv = Invoice.objects.get()
    client.post(reverse("invoice_pay", args=[payment_token(inv)]))
    p = Payment.objects.get(matched_invoice=inv)
    assert (p.amount, p.match_method) == (inv.total, "online")
    client.post(reverse("invoice_pay", args=[payment_token(inv)]))  # paying twice adds nothing
    assert Payment.objects.filter(matched_invoice=inv).count() == 1


def test_admin_mark_paid_records_a_payment(admin_client, client, settings):
    settings.N8N_INVOICE_WEBHOOK = settings.N8N_PAYMENT_WEBHOOK = ""
    place_order(client)
    inv = Invoice.objects.get()
    admin_client.post(reverse("admin:orders_order_changelist"), {"action": "action_mark_paid", "_selected_action": [inv.order_id]})
    assert Payment.objects.get(matched_invoice=inv).match_method == "manual"


def test_order_sends_invoice_only_and_password_link_comes_after_payment(client, settings, django_capture_on_commit_callbacks):
    settings.N8N_INVOICE_WEBHOOK, settings.N8N_PAYMENT_WEBHOOK = WEBHOOKS["N8N_INVOICE_WEBHOOK"], WEBHOOKS["N8N_PAYMENT_WEBHOOK"]
    with patch("apps.billing.notify.post_webhook") as hook, django_capture_on_commit_callbacks(execute=True):
        place_order(client)
    inv = Invoice.objects.get()
    assert "account_url" not in hook.call_args.args[1]
    assert inv.customer.user is None  # no login before payment
    with patch("apps.billing.notify.post_webhook") as hook, django_capture_on_commit_callbacks(execute=True):
        client.post(reverse("invoice_pay", args=[payment_token(inv)]))
    payload = hook.call_args.args[1]
    acc = Account.objects.get(customer=inv.customer)
    assert "/accounts/set-password/" in payload["set_password_url"]
    assert payload["end_date"] == f"{acc.end_date:%d/%m/%Y}"


def test_returning_customer_gets_login_link_and_pay_button_in_my_account(client, settings, django_capture_on_commit_callbacks):
    from django.contrib.auth import get_user_model
    from apps.customers.models import Customer
    settings.N8N_INVOICE_WEBHOOK, settings.N8N_PAYMENT_WEBHOOK = WEBHOOKS["N8N_INVOICE_WEBHOOK"], WEBHOOKS["N8N_PAYMENT_WEBHOOK"]
    user = get_user_model().objects.create_user("pay@example.com", "pay@example.com", "Pass-word-12345")
    Customer.objects.create(email="pay@example.com", name="Pay Person", user=user)
    with patch("apps.billing.notify.post_webhook"):
        place_order(client)
    inv = Invoice.objects.get()
    client.force_login(user)
    assert payment_token(inv).encode() in client.get(reverse("customer_home")).content  # Pay button
    with patch("apps.billing.notify.post_webhook") as hook, django_capture_on_commit_callbacks(execute=True):
        client.post(reverse("invoice_pay", args=[payment_token(inv)]))
    payload = hook.call_args.args[1]
    assert payload["set_password_url"].endswith("/accounts/login/") and payload["end_date"]
