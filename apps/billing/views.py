import io
import uuid
from collections import Counter

from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.management.base import CommandError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.imports.common import parse_date, parse_decimal
from apps.imports.importers.bank import content_hash, iter_bank_rows

from .matching import OpenInvoiceIndex, resolve_conflicts, suggest
from .models import Invoice, Payment
from .services import InvoiceError, mark_invoice_paid

MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def decode_upload(raw: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("file is not text")


@staff_member_required
def bank_upload(request):
    if request.method == "POST":
        upload = request.FILES.get("file")
        if not upload:
            messages.error(request, "Choose the KBC CSV file first.")
            return redirect("bank_upload")
        if upload.size > MAX_UPLOAD_BYTES:
            messages.error(request, "The file is too large (limit 5 MB).")
            return redirect("bank_upload")
        try:
            text = decode_upload(upload.read())
            rows = list(iter_bank_rows(io.StringIO(text, newline="")))
        except (ValueError, CommandError) as exc:
            messages.error(request, f"Cannot read this file: {exc} Is it the KBC export with semicolons?")
            return redirect("bank_upload")

        batch = uuid.uuid4().hex[:12]
        seen, stats = Counter(), Counter()
        with transaction.atomic():
            for _, row in rows:
                amount, booking = parse_decimal(row[2]), parse_date(row[1])
                if amount is None or booking is None:
                    stats["unreadable"] += 1
                    continue
                if amount <= 0:
                    stats["outgoing"] += 1
                    continue
                base = content_hash(row)
                occurrence = seen[base]
                seen[base] += 1
                payment, created = Payment.objects.get_or_create(
                    line_hash=content_hash(row, occurrence),
                    defaults=dict(booking_date=booking, amount=amount, counterparty_name=row[4].strip()[:200],
                                  counterparty_account=row[5].replace(" ", "")[:64], message=row[6].strip(), imported_from=upload.name[:200]),
                )
                stats["new" if created else "known"] += 1
                if payment.matched_invoice_id is None:
                    payment.upload_batch = batch
                    payment.save(update_fields=["upload_batch"])
                else:
                    stats["already_matched"] += 1
        messages.success(request, f"{stats['new']} new and {stats['known']} known incoming payments read; {stats['outgoing']} outgoing lines skipped.")
        return redirect("bank_review", batch=batch)
    return render(request, "bank/upload.html")


def build_review(batch):
    payments = list(Payment.objects.filter(upload_batch=batch, matched_invoice__isnull=True, amount__gt=0).order_by("booking_date", "id"))
    index = OpenInvoiceIndex()
    rows = resolve_conflicts([(p, suggest(p.amount, p.message, p.counterparty_name, index, p.booking_date)) for p in payments])
    return {k: [(p, s) for p, s in rows if s.status == k] for k in ("matched", "uncertain", "unmatched")}


@staff_member_required
def bank_review(request, batch):
    groups = build_review(batch)
    done = Payment.objects.filter(upload_batch=batch, matched_invoice__isnull=False).count()
    return render(request, "bank/review.html", {
        "batch": batch, "groups": groups, "done": done,
        "counts": {k: len(v) for k, v in groups.items()},
    })


def confirm_match(payment, invoice, method):
    """Link payment and invoice, mark the invoice paid (wrong amount when it differs) and activate the account."""
    with transaction.atomic():
        invoice, _ = mark_invoice_paid(invoice, paid_date=payment.booking_date, amount=payment.amount)
        payment.matched_invoice = invoice
        payment.match_method = method
        payment.save(update_fields=["matched_invoice", "match_method"])
    return invoice


@staff_member_required
@require_POST
def bank_confirm(request, batch):
    """One-click confirmation of one payment (invoice_number chosen or typed) or of all 'matched' rows."""
    if request.POST.get("all_matched"):
        done = failed = 0
        for payment, s in build_review(batch)["matched"]:
            try:
                confirm_match(payment, s.invoice, s.method)
                done += 1
            except InvoiceError:
                failed += 1
        messages.success(request, f"{done} payments confirmed." + (f" {failed} skipped (invoice already paid)." if failed else ""))
        return redirect("bank_review", batch=batch)

    payment = get_object_or_404(Payment, pk=request.POST.get("payment_id"), upload_batch=batch, matched_invoice__isnull=True)
    number = (request.POST.get("invoice_number") or "").strip().upper()
    invoices = list(Invoice.objects.filter(number__iexact=number, status="open")) if number else []
    if len(invoices) != 1:
        messages.error(request, "Enter the number of exactly one open invoice." if not invoices else "That number belongs to several open invoices; fix it in the admin.")
        return redirect("bank_review", batch=batch)
    invoice = invoices[0]
    s = suggest(payment.amount, payment.message, payment.counterparty_name, OpenInvoiceIndex([invoice]), payment.booking_date)
    method = s.method if s.invoice is not None and s.invoice.pk == invoice.pk and s.method else "manual"
    try:
        confirm_match(payment, invoice, method)
    except InvoiceError as exc:
        messages.error(request, str(exc))
    else:
        label = invoice.get_status_display()
        messages.success(request, f"Invoice {invoice.number} marked as {label.lower()}.")
    return redirect("bank_review", batch=batch)


@staff_member_required
def dashboard(request):
    from datetime import date

    from django.utils import timezone

    from .dashboard import collect

    as_of = timezone.localdate()
    raw = request.GET.get("as_of")
    if raw:
        try:
            as_of = date.fromisoformat(raw)
        except ValueError:
            messages.error(request, "as_of must look like 2026-06-30.")
    return render(request, "dashboard.html", collect(as_of))
