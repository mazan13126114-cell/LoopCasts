import logging

from django.conf import settings
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from apps.accounts.services import set_password_link
from apps.billing.models import Invoice
from apps.billing.payment_link import invoice_id_from_token, payment_url
from apps.billing.reference import reference_or_blank
from apps.billing import mollie_pay
from apps.billing.services import InvoiceError, create_invoice, mark_invoice_paid, record_payment

from .forms import OrderForm
from .models import Order, Product
from .services import create_pending_order

SESSION_KEY = "last_order_id"
log = logging.getLogger(__name__)


def order_form(request):
    initial = {}
    product = Product.objects.filter(code=request.GET.get("product", "")).first()
    if product:
        initial["product"] = product.pk  # renewal e-mails link to /order/?product=yearly
    form = OrderForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        order = create_pending_order(form.cleaned_data)
        create_invoice(order)  # invoiced straight away; n8n e-mails it to the customer
        request.session[SESSION_KEY] = order.pk  # the confirmation is only shown to the person who ordered
        return redirect("order_confirmation")
    return render(request, "orders/order_form.html", {"form": form})


def order_confirmation(request):
    order_id = request.session.get(SESSION_KEY)
    if not order_id:
        return redirect("order_form")
    order = get_object_or_404(Order.objects.select_related("product", "course", "customer"), pk=order_id)
    invoice = order.invoices.exclude(status="cancelled").order_by("-id").first()
    return render(request, "orders/order_confirmation.html", {
        "order": order, "invoice": invoice,
        "pay_url": payment_url(invoice) if invoice and invoice.status == "open" else None,
    })


def invoice_pay(request, token):
    """Payment page reached from the QR code or the e-mail link. The signed token is the only key."""
    invoice_id = invoice_id_from_token(token)
    if invoice_id is None:
        raise Http404
    invoice = get_object_or_404(Invoice.objects.select_related("order__product", "order__course", "customer"), pk=invoice_id)
    ctx = {
        "invoice": invoice, "reference": reference_or_blank(invoice.number) or invoice.number,
        "iban": settings.COMPANY_IBAN, "bic": settings.COMPANY_BIC,
        "emails_on": bool(settings.N8N_PAYMENT_WEBHOOK), "mollie": mollie_pay.enabled(),
    }
    paid_now = False
    if ctx["mollie"]:
        if request.method == "POST" and invoice.status == "open":
            try:
                return redirect(mollie_pay.start_checkout(invoice))
            except Exception:  # noqa: BLE001 - Mollie unreachable or key wrong: show a message, never a crash
                log.exception("Mollie checkout could not be started for invoice %s", invoice.pk)
                ctx["error"] = "The payment page of Mollie could not be opened. Please try again in a moment."
        elif request.GET.get("return") and invoice.status == "open":
            try:
                status = mollie_pay.settle(invoice)
            except Exception:  # noqa: BLE001
                log.exception("Mollie status check failed for invoice %s", invoice.pk)
                status = "error"
            paid_now = status == "paid"
            ctx["mollie_status"] = status
    elif request.method == "POST" and invoice.status == "open":
        try:
            invoice, account = mark_invoice_paid(invoice, notify=False)
        except InvoiceError as exc:
            ctx["error"] = str(exc)
        else:
            record_payment(invoice, "online", "payment page")
            paid_now = True
    if paid_now:
        invoice.refresh_from_db()
        ctx["invoice"] = invoice
        ctx["just_paid"] = True
        user = None
        if invoice.customer:
            invoice.customer.refresh_from_db()  # the login user was created during mark_invoice_paid
            user = invoice.customer.user
        if not ctx["emails_on"] and user and not user.has_usable_password():
            ctx["set_password_url"] = set_password_link(user)  # fallback when n8n is not configured
    return render(request, "orders/invoice_pay.html", ctx)
