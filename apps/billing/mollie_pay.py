"""Mollie checkout for invoices. Django always asks Mollie for the status itself; nothing from the browser is trusted."""
from decimal import Decimal

from django.conf import settings
from mollie.api.client import Client

from .payment_link import payment_url
from .services import InvoiceError, mark_invoice_paid, record_payment

FINAL_FAILED = ("failed", "canceled", "expired")


def enabled():
    return bool(settings.MOLLIE_API_KEY)


def _client():
    client = Client()
    client.set_api_key(settings.MOLLIE_API_KEY)
    return client


def start_checkout(invoice):
    """Mollie checkout URL for an open invoice; reuses a Mollie payment that is still open."""
    client = _client()
    if invoice.mollie_payment_id:
        existing = client.payments.get(invoice.mollie_payment_id)
        if existing.status == "open" and existing.checkout_url:
            return existing.checkout_url
    payment = client.payments.create({
        "amount": {"currency": "EUR", "value": f"{invoice.total:.2f}"},
        "description": f"LoopCasts invoice {invoice.number}",
        "redirectUrl": payment_url(invoice) + "?return=1",
        "metadata": {"invoice_id": invoice.pk, "invoice_number": invoice.number},
    })
    invoice.mollie_payment_id = payment.id
    invoice.save(update_fields=["mollie_payment_id"])
    return payment.checkout_url


def settle(invoice):
    """Ask Mollie about the invoice's payment. Marks the invoice paid when Mollie says paid. Returns Mollie's status."""
    if not invoice.mollie_payment_id:
        return "none"
    payment = _client().payments.get(invoice.mollie_payment_id)
    meta = payment.metadata or {}
    if str(meta.get("invoice_id")) != str(invoice.pk):
        return "mismatch"
    if payment.status != "paid":
        return payment.status
    if invoice.status != "open":
        return "paid"  # already settled by an earlier return
    amount = Decimal(payment.amount["value"])
    try:
        invoice, _ = mark_invoice_paid(invoice, amount=amount, notify=False)
    except InvoiceError:
        return "paid"
    record_payment(invoice, "mollie", f"Mollie {payment.id}")
    return "paid"
