"""Stripe Checkout for invoices. Django always asks Stripe for the status itself; nothing from the browser is trusted."""
from decimal import Decimal

import stripe
from django.conf import settings

from .payment_link import payment_url
from .services import InvoiceError, mark_invoice_paid, record_payment


def enabled():
    return bool(settings.STRIPE_SECRET_KEY)


def _client():
    return stripe.StripeClient(settings.STRIPE_SECRET_KEY)


def start_checkout(invoice):
    """Stripe Checkout URL for an open invoice; reuses a checkout session that is still open."""
    sessions = _client().v1.checkout.sessions
    if invoice.checkout_session_id:
        existing = sessions.retrieve(invoice.checkout_session_id)
        if existing.status == "open" and existing.url:
            return existing.url
    back = payment_url(invoice) + "?return=1"
    params = {
        "mode": "payment",
        "line_items": [{
            "quantity": 1,
            "price_data": {"currency": "eur", "unit_amount": int(invoice.total * 100),
                           "product_data": {"name": f"LoopCasts invoice {invoice.number}"}},
        }],
        "success_url": back,
        "cancel_url": back,
        "client_reference_id": str(invoice.pk),
        "metadata": {"invoice_id": str(invoice.pk), "invoice_number": invoice.number},
    }
    if invoice.customer and invoice.customer.email:
        params["customer_email"] = invoice.customer.email
    session = sessions.create(params=params)
    invoice.checkout_session_id = session.id
    invoice.save(update_fields=["checkout_session_id"])
    return session.url


def settle(invoice, session_id=None):
    """Ask Stripe about the invoice's checkout (the stored one, or `session_id` from a webhook).
    Marks the invoice paid when Stripe says paid. Returns "paid", "not_paid", "none" or "mismatch"."""
    session_id = session_id or invoice.checkout_session_id
    if not session_id:
        return "none"
    session = _client().v1.checkout.sessions.retrieve(session_id)
    if str(session.metadata["invoice_id"]) != str(invoice.pk):
        return "mismatch"
    if session.payment_status != "paid":
        return "not_paid"
    if invoice.status != "open":
        return "paid"  # already settled by an earlier return
    amount = Decimal(session.amount_total) / 100
    try:
        invoice, _ = mark_invoice_paid(invoice, amount=amount, notify=False)
    except InvoiceError:
        return "paid"
    record_payment(invoice, "stripe", f"Stripe {session.id}")
    return "paid"


def handle_webhook(payload, signature):
    """Verify a Stripe webhook and settle the invoice it is about. Returns an HTTP status code for Stripe."""
    try:
        event = stripe.Webhook.construct_event(payload, signature, settings.STRIPE_WEBHOOK_SECRET)
    except (ValueError, stripe.SignatureVerificationError):
        return 400
    if event.type not in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        return 200
    from .models import Invoice
    obj = event.data.object
    invoice = Invoice.objects.filter(pk=str(obj.metadata["invoice_id"])).first() if obj.metadata else None
    if invoice is None:
        return 200
    settle(invoice, session_id=obj.id)  # fetches the session from Stripe again: the webhook body is not trusted
    return 200
