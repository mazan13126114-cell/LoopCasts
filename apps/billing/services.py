"""Invoice workflow: create an invoice for an order, and register that it was paid."""
from decimal import Decimal

from django.core.files.base import ContentFile
from django.db import transaction
from django.utils import timezone

from apps.accounts.services import activate_account

from .models import Invoice
from .numbering import next_invoice_number
from .pdf import render_invoice_pdf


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
    pdf = render_invoice_pdf(invoice, customer, describe_order(order), order=order)
    invoice.pdf.save(f"{invoice.number}.pdf", ContentFile(pdf), save=True)
    order.status = "invoiced"
    order.invoice_nr = invoice.number
    order.save(update_fields=["status", "invoice_nr"])
    return invoice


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
    invoice.status = "paid_wrong_amount" if wrong else "paid"
    invoice.paid_date = paid_date
    invoice.save(update_fields=["status", "paid_date"])
    account = None
    order = invoice.order
    if order is not None:
        order.status = "paid"
        order.save(update_fields=["status"])
        account = activate_account(order, start=paid_date, notify=notify)
    return invoice, account
