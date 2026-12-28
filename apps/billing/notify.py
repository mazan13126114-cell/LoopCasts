"""Calls to the n8n webhooks that send the invoice and payment e-mails."""
import json
import logging
import urllib.request

from django.conf import settings

log = logging.getLogger(__name__)


def absolute(url_path):
    return settings.SITE_URL.rstrip("/") + url_path


def post_webhook(url, payload):
    """POST JSON to n8n. Never raises: an e-mail problem must not break an order or a payment."""
    if not url:
        return False
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return 200 <= resp.status < 300
    except Exception as exc:  # noqa: BLE001 - any network failure is logged, not raised
        log.warning("n8n webhook failed (%s): %s", url, type(exc).__name__)
        return False


def send_invoice_email(invoice, pay_url, reference, account_url=""):
    return post_webhook(settings.N8N_INVOICE_WEBHOOK, {
        "customer_email": invoice.customer.email if invoice.customer else "",
        "invoice_number": invoice.number,
        "total": f"{invoice.total:.2f}",
        "payment_reference": reference,
        "payment_url": pay_url,
        "pdf_url": absolute(invoice.pdf.url) if invoice.pdf else "",
        "account_url": account_url,
    })


def send_payment_email(invoice, product_name, set_password_url, receipt_url, end_date=""):
    return post_webhook(settings.N8N_PAYMENT_WEBHOOK, {
        "customer_email": invoice.customer.email if invoice.customer else "",
        "invoice_number": invoice.number,
        "product_name": product_name,
        "set_password_url": set_password_url,
        "receipt_url": receipt_url,
        "end_date": end_date,
    })
