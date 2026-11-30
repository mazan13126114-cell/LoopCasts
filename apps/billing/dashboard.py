"""Numbers for the staff dashboard (one function, so it can be tested without a browser)."""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Sum

from apps.accounts.models import Account
from apps.courses.models import Video
from apps.marketing.models import NewsletterContact
from apps.orders.models import Order

from .models import Invoice
from .numbering import NUMBER_RE, find_gaps_and_duplicates
from .reminders import needs_follow_up


def collect(as_of):
    open_invoices = Invoice.objects.filter(status="open")
    agg = open_invoices.aggregate(total=Sum("total"), n=Count("id"))
    cutoff = as_of - timedelta(days=30)
    old = open_invoices.filter(issue_date__lt=cutoff)
    old_agg = old.aggregate(total=Sum("total"), n=Count("id"))

    expiring = Account.objects.filter(active=True, end_date__gte=as_of, end_date__lte=as_of + timedelta(days=30)).select_related("customer", "product")
    overdue_accounts = Account.objects.filter(active=True, end_date__lt=as_of)
    public_videos = Video.objects.exclude(privacy="disable").select_related("course")
    unsub_still_mailed = NewsletterContact.objects.filter(consent_status="unsubscribed", on_send_list=True)

    # Gaps and duplicates are checked on the yearly-style numbers (2026-0001); monthly numbers (M26-01-001) have their own series.
    numbers = list(Invoice.objects.values_list("number", flat=True))
    regular = [n for n in numbers if NUMBER_RE.match(n)]
    gaps, duplicates = find_gaps_and_duplicates(regular)

    unverified_discounts = Order.objects.filter(discount_status="claimed_unverified").count()

    # Web orders waiting for a staff action (no invoice yet).
    new_web_orders = (
        Order.objects.filter(status__in=("pending", "invoiced"), source="web")
        .select_related("customer", "product")
        .order_by("order_date")
    )

    follow_up = needs_follow_up(as_of)

    return {
        "as_of": as_of,
        "follow_up_count": follow_up.count(),
        "follow_up": list(follow_up.select_related("customer")[:50]),
        "unverified_discount_count": unverified_discounts,
        "new_web_order_count": new_web_orders.count(),
        "new_web_orders": list(new_web_orders[:50]),
        "open_total": agg["total"] or Decimal("0.00"),
        "open_count": agg["n"],
        "old_total": old_agg["total"] or Decimal("0.00"),
        "old_count": old_agg["n"],
        "old_cutoff": cutoff,
        "open_list": list(open_invoices.order_by("issue_date")[:50]),
        "expiring_count": expiring.count(),
        "expiring": list(expiring.order_by("end_date")[:50]),
        "overdue_account_count": overdue_accounts.count(),
        "overdue_accounts": list(overdue_accounts.select_related("customer", "product").order_by("end_date")[:50]),
        "public_video_count": public_videos.count(),
        "public_videos": list(public_videos[:50]),
        "unsub_count": unsub_still_mailed.count(),
        "gaps": gaps,
        "duplicates": duplicates,
    }
