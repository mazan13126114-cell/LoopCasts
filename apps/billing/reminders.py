"""Who gets a reminder today. n8n only sends; every rule lives here.

Invoices: open, issued more than 30 days ago, not on hold, no unconfirmed candidate payment from the last 14 days,
at most 2 automatic reminders, 14 days apart. A third reminder is never automatic: it goes to the dashboard.
Renewals: yearly and team accounts ending within 30 days and not renewed, at most 2 notices per period, 14 days apart.
"""
from datetime import timedelta

from django.conf import settings
from django.db.models import Count, Max, Q

from apps.accounts.services import renewal_candidates

from .matching import OpenInvoiceIndex, suggest
from .models import Invoice, Payment, Reminder

OVERDUE_DAYS = 30
SPACING_DAYS = 14
MAX_AUTOMATIC = 2
RENEWAL_WINDOW_DAYS = 30
RENEWAL_PRODUCTS = ("yearly", "team")


def mask_email(email):
    local, _, domain = (email or "").partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"


def test_mode():
    return not settings.REMINDERS_LIVE


def recipient(email):
    return email if settings.REMINDERS_LIVE else settings.REMINDERS_TEST_EMAIL


def candidate_invoice_ids(today, invoices):
    """Open invoices that the bank-matching rules link to a recent payment nobody has confirmed yet."""
    payments = Payment.objects.filter(matched_invoice__isnull=True, amount__gt=0, booking_date__gte=today - timedelta(days=SPACING_DAYS))
    if not payments.exists():
        return set()
    index = OpenInvoiceIndex(invoices)
    ids = set()
    for p in payments:
        s = suggest(p.amount, p.message, p.counterparty_name, index, p.booking_date)
        if s.status in ("matched", "uncertain"):
            ids.update(inv.pk for inv in ([s.invoice] if s.invoice else []) + list(s.alternatives))
    return ids


def _overdue_base(today):
    return (
        Invoice.objects.filter(status="open", reminders_on_hold=False, issue_date__lt=today - timedelta(days=OVERDUE_DAYS))
        .exclude(customer__isnull=True).exclude(customer__email="")
        .annotate(sent=Count("reminders"), last_sent=Max("reminders__sent_on"))
    )


def invoices_due(today, cap=None):
    cap = settings.REMINDERS_DAILY_CAP if cap is None else cap
    qs = _overdue_base(today).filter(sent__lt=MAX_AUTOMATIC).filter(
        Q(last_sent__isnull=True) | Q(last_sent__lte=today - timedelta(days=SPACING_DAYS))
    ).select_related("customer").order_by("issue_date", "number")
    candidates = list(qs)
    blocked = candidate_invoice_ids(today, candidates)
    return [inv for inv in candidates if inv.pk not in blocked][:cap]


def needs_follow_up(today):
    """Invoices for a person: 2 reminders sent and 14 days passed, or reminders on hold."""
    third_due = _overdue_base(today).filter(sent__gte=MAX_AUTOMATIC, last_sent__lte=today - timedelta(days=SPACING_DAYS))
    on_hold = Invoice.objects.filter(status="open", reminders_on_hold=True)
    return Invoice.objects.filter(Q(pk__in=third_due.values("pk")) | Q(pk__in=on_hold.values("pk"))).order_by("issue_date")


def renewals_due(today, cap=None):
    cap = settings.REMINDERS_DAILY_CAP if cap is None else cap
    due = []
    for acc in renewal_candidates(today, RENEWAL_WINDOW_DAYS):
        if not acc.product or acc.product.code not in RENEWAL_PRODUCTS or not acc.customer.email:
            continue
        notices = list(Reminder.objects.filter(kind="renewal", account=acc, period_end=acc.end_date).values_list("sent_on", flat=True))
        if len(notices) >= MAX_AUTOMATIC or (notices and max(notices) > today - timedelta(days=SPACING_DAYS)):
            continue
        acc.notice_number = len(notices) + 1
        due.append(acc)
        if len(due) >= cap:
            break
    return due


def record(kind, target_id, today):
    """Store one sent reminder. A repeat within 14 days returns the existing row (retries never count twice).
    Returns (reminder, created) or raises LookupError / ValueError."""
    if kind == "invoice":
        invoice = Invoice.objects.filter(pk=target_id).first()
        if invoice is None:
            raise LookupError("invoice not found")
        recent = Reminder.objects.filter(kind="invoice", invoice=invoice, sent_on__gt=today - timedelta(days=SPACING_DAYS)).first()
        if recent:
            return recent, False
        n = Reminder.objects.filter(kind="invoice", invoice=invoice).count() + 1
        return Reminder.objects.create(kind="invoice", invoice=invoice, number=n, sent_on=today, test_mode=test_mode()), True
    if kind == "renewal":
        from apps.accounts.models import Account
        account = Account.objects.filter(pk=target_id).first()
        if account is None:
            raise LookupError("account not found")
        same_period = Reminder.objects.filter(kind="renewal", account=account, period_end=account.end_date)
        recent = same_period.filter(sent_on__gt=today - timedelta(days=SPACING_DAYS)).first()
        if recent:
            return recent, False
        return Reminder.objects.create(kind="renewal", account=account, period_end=account.end_date,
                                       number=same_period.count() + 1, sent_on=today, test_mode=test_mode()), True
    raise ValueError("kind must be 'invoice' or 'renewal'")


EXPIRED_NOTICE_DAYS = 7


def expire_due_accounts(today, cap=None):
    """Switch off every active account whose end date has passed, and return the ones to e-mail.

    Only accounts that ended in the last 7 days get an e-mail (older ones are long-forgotten data); a customer
    with another active account for the same product is not e-mailed. Each e-mail is recorded once.
    """
    from django.db import transaction

    from apps.accounts.models import Account

    cap = settings.REMINDERS_DAILY_CAP if cap is None else cap
    with transaction.atomic():
        due = list(Account.objects.select_for_update().filter(active=True, end_date__lt=today)
                   .select_related("customer", "product").order_by("-end_date", "id"))
        Account.objects.filter(pk__in=[a.pk for a in due], active=True).update(active=False)
        notify = []
        for acc in due:
            if len(notify) >= cap or acc.end_date < today - timedelta(days=EXPIRED_NOTICE_DAYS):
                continue
            if not acc.customer.email or not acc.product:
                continue
            still_active = Account.objects.filter(customer=acc.customer, product=acc.product, active=True).exists()
            already = Reminder.objects.filter(kind="expired", account=acc, period_end=acc.end_date).exists()
            if still_active or already:
                continue
            Reminder.objects.create(kind="expired", account=acc, period_end=acc.end_date, number=1, sent_on=today, test_mode=test_mode())
            notify.append(acc)
    return len(due), notify
