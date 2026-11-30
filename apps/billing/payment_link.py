"""Signed, unguessable payment links for invoices (used in the QR code and the invoice e-mail)."""
from django.conf import settings
from django.core import signing
from django.urls import reverse

SALT = "loopcasts.invoice-payment"
MAX_AGE = 60 * 60 * 24 * 60  # 60 days


def payment_token(invoice):
    return signing.dumps({"i": invoice.pk, "n": invoice.number}, salt=SALT)


def payment_url(invoice):
    return settings.SITE_URL.rstrip("/") + reverse("invoice_pay", kwargs={"token": payment_token(invoice)})


def invoice_id_from_token(token):
    """Invoice pk for a valid token, or None when the token is forged, damaged or expired."""
    try:
        data = signing.loads(token, salt=SALT, max_age=MAX_AGE)
    except signing.BadSignature:
        return None
    return data.get("i")
