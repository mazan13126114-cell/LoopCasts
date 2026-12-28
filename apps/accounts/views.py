from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import render
from django.utils import timezone

from apps.billing.models import Invoice
from apps.billing.payment_link import payment_url

from .models import Account


def subscription_status(account, today):
    """(label, css class) shown in the customer area."""
    if not account.active:
        return "inactive", "bad"
    if account.end_date is None:
        return "active (no end date)", "ok"
    if account.end_date < today:
        return "expired", "bad"
    days = (account.end_date - today).days
    return (f"active, ends in {days} days", "warn") if days <= 30 else ("active", "ok")


@login_required
def customer_home(request):
    customer = getattr(request.user, "customer", None)
    today = timezone.localdate()
    accounts, invoices = [], []
    if customer is not None:
        for acc in Account.objects.filter(customer=customer).select_related("product").order_by("-end_date"):
            label, css = subscription_status(acc, today)
            accounts.append({"account": acc, "label": label, "css": css})
        invoices = list(Invoice.objects.filter(customer=customer).order_by("-issue_date", "-number"))
        for inv in invoices:
            inv.pay_url = payment_url(inv) if inv.status == "open" else ""
    return render(request, "customer/home.html", {"customer": customer, "accounts": accounts, "invoices": invoices})


@login_required
def invoice_pdf(request, pk):
    """A customer may only download their own invoices (others get 404, not 403, so ids reveal nothing)."""
    customer = getattr(request.user, "customer", None)
    invoice = Invoice.objects.filter(pk=pk, customer=customer).first() if customer else None
    if invoice is None or not invoice.pdf:
        raise Http404
    return FileResponse(invoice.pdf.open("rb"), content_type="application/pdf", filename=f"{invoice.number}.pdf")
