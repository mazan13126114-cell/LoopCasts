"""Invoice workflow: create an invoice for an order, and register that it was paid."""
from decimal import Decimal

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounts.services import activate_account, ensure_user, set_password_link

from . import notify as n8n
from .models import Invoice, Payment
from .numbering import next_invoice_number
from .payment_link import payment_url
from .pdf import render_invoice_pdf, render_receipt_pdf
from .reference import reference_for_invoice


class InvoiceError(Exception):
    """A readable reason why an invoice could not be created or paid."""


def describe_order(order):
    text = order.product.name
    if order.course:
        text += f" - {order.course.title}"
    return text


@transaction.atomic
def create_invoice(order, today=None):
    """Next number (locked counter), PDF with payment reference, order becomes 'invoiced'."""
    today = today or timezone.localdate()
    order = type(order).objects.select_for_update().select_related("customer", "product", "course").get(pk=order.pk)
    if order.status != "pending":
        raise InvoiceError(f"order is {order.status}, only pending orders can be invoiced")
    if order.invoices.exclude(status="cancelled").exists():
        raise InvoiceError("order already has an invoice")
    customer = order.customer
    invoice = Invoice(
        number=next_invoice_number(today.year), order=order, customer=customer,
        customer_name_snapshot=customer.company or customer.name or customer.email, issue_date=today,
        amount_excl=order.price_excl, vat=order.vat_amount, total=order.total, status="open",
    )
    invoice.save()
    pay_url = payment_url(invoice)
    pdf = render_invoice_pdf(invoice, customer, describe_order(order), order=order, pay_url=pay_url)
    invoice.pdf.save(f"{invoice.number}.pdf", ContentFile(pdf), save=True)
    order.status = "invoiced"
    order.invoice_nr = invoice.number
    order.save(update_fields=["status", "invoice_nr"])
    reference = reference_for_invoice(invoice.number)
    transaction.on_commit(lambda: n8n.send_invoice_email(invoice, pay_url, reference))
    return invoice


def account_link(customer):
    """One-time set-password link for a customer without a password yet, otherwise the login page."""
    user = ensure_user(customer)
    return set_password_link(user) if not user.has_usable_password() else n8n.absolute(reverse("login"))


def end_date_text(account):
    if account is None:
        return ""
    return f"{account.end_date:%d/%m/%Y}" if account.end_date else "no end date (lifetime access to this course)"


def record_payment(invoice, method, source):
    """Payment row for a payment that did not come from a bank file (online page, admin, Claude)."""
    return Payment.objects.create(
        booking_date=invoice.paid_date or timezone.localdate(), amount=invoice.total,
        counterparty_name=invoice.customer_name_snapshot, message=f"Invoice {invoice.number}",
        matched_invoice=invoice, match_method=method, imported_from=source,
    )


def save_receipt(invoice, description):
    """Write the receipt PDF to media/receipts/ and return its absolute URL."""
    path = f"receipts/{invoice.number}.pdf"
    if default_storage.exists(path):
        default_storage.delete(path)
    path = default_storage.save(path, ContentFile(render_receipt_pdf(invoice, description)))
    return n8n.absolute(default_storage.url(path))


@transaction.atomic
def mark_invoice_paid(invoice, paid_date=None, amount=None, notify=True):
    """Invoice -> paid (or paid_wrong_amount when `amount` differs from the total), order -> paid, account activated.

    A payment equal to the price WITHOUT VAT is a wrong amount (the customer forgot the VAT).
    Returns (invoice, account).
    """
    paid_date = paid_date or timezone.localdate()
    invoice = Invoice.objects.select_for_update().select_related("order", "customer").get(pk=invoice.pk)
    if invoice.status in ("paid", "paid_wrong_amount"):
        raise InvoiceError("invoice is already paid")
    if invoice.status == "cancelled":
        raise InvoiceError("invoice is cancelled")
    wrong = amount is not None and Decimal(amount) != invoice.total
    new_status = "paid_wrong_amount" if wrong else "paid"
    # Conditional update: of two simultaneous confirmations (e.g. Stripe webhook and the customer's return) only one
    # can move the invoice out of "open". SQLite ignores select_for_update, so the row lock alone is not enough.
    if not Invoice.objects.filter(pk=invoice.pk, status="open").update(status=new_status, paid_date=paid_date):
        raise InvoiceError("invoice is already paid")
    invoice.status, invoice.paid_date = new_status, paid_date
    account = None
    order = invoice.order
    if order is not None:
        order.status = "paid"
        order.save(update_fields=["status"])
        account = activate_account(order, start=paid_date, notify=notify)
        if settings.N8N_PAYMENT_WEBHOOK:
            description = describe_order(order)
            receipt_url = save_receipt(invoice, description)
            password_url = account_link(order.customer)
            end_date = end_date_text(account)
            transaction.on_commit(lambda: n8n.send_payment_email(invoice, description, password_url, receipt_url, end_date))
    return invoice, account
