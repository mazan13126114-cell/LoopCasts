"""LoopCasts MCP server.

Exposes 9 read-only tools over the Django ORM so an AI assistant can answer
questions from the app's data.  Run with:

  # stdio (Claude Desktop):
  python mcp_server/server.py

  # Streamable HTTP (deployed demo), via mcp_server/asgi.py:
  uvicorn mcp_server.asgi:app --host 0.0.0.0 --port 8001

Sync tool functions are automatically run in a worker thread by the MCP SDK
(anyio.to_thread.run_sync), so blocking Django ORM calls are safe.
"""
import os
import sys

# --- Django bootstrap (must run before any model import) ---
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import django  # noqa: E402

django.setup()

# --- Standard library and third-party ---
from datetime import date, timedelta
from decimal import Decimal
from typing import Annotated

from mcp.server import MCPServer

# --- Django models and business logic ---
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.accounts.models import Account
from apps.billing.models import Invoice, Payment
from apps.billing.numbering import NUMBER_RE, find_gaps_and_duplicates
from apps.billing.vat import EU_COUNTRIES, calculate_vat
from apps.courses.models import Course, Video
from apps.imports.models import ImportIssue
from apps.marketing.models import NewsletterContact
from apps.orders.models import Order

MAX_ROWS = 50


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mask_name(name: str) -> str:
    """'John Doe' → 'J***'  (first initial only)."""
    name = (name or "").strip()
    return (name[0] + "***") if name else "***"


def _mask_email(email: str) -> str:
    """'john@example.com' → 'j***@example.com'."""
    if not email or "@" not in email:
        return "***"
    local, domain = email.rsplit("@", 1)
    return (local[0] + "***@" + domain) if local else ("***@" + domain)


def _today() -> date:
    return timezone.localdate()


def _d(value) -> str:
    """Decimal → '123.45'."""
    return str(Decimal(value).quantize(Decimal("0.01")))


# ---------------------------------------------------------------------------
# MCP server instance
# ---------------------------------------------------------------------------

mcp = MCPServer("LoopCasts Admin", version="1.0.0")


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@mcp.tool()
def overdue_invoices(
    min_days_overdue: Annotated[int, "Minimum days overdue (1–365)"] = 30,
    limit: Annotated[int, "Maximum rows to return (1–50)"] = 20,
) -> dict:
    """List open invoices that have been outstanding longer than min_days_overdue days.

    Returns each invoice's number, masked customer name, amount excl. VAT, total,
    days overdue, and the aggregate total for all matching invoices.  Results are
    capped at 50 rows; a 'truncated' flag is set when more exist.
    """
    min_days_overdue = max(1, min(365, int(min_days_overdue)))
    limit = max(1, min(MAX_ROWS, int(limit)))

    cutoff = _today() - timedelta(days=min_days_overdue)
    qs = Invoice.objects.filter(status="open", issue_date__lte=cutoff).order_by("issue_date")
    total_count = qs.count()
    agg = qs.aggregate(total=Sum("total"))

    rows = []
    for inv in qs[: limit + 1]:
        rows.append({
            "number": inv.number,
            "customer": _mask_name(inv.customer_name_snapshot),
            "amount_excl": _d(inv.amount_excl),
            "total": _d(inv.total),
            "days_overdue": (_today() - inv.issue_date).days,
            "issue_date": str(inv.issue_date),
        })

    truncated = len(rows) > limit
    if truncated:
        rows = rows[:limit]

    return {
        "invoices": rows,
        "count": total_count,
        "aggregate_total": _d(agg["total"] or 0),
        "truncated": truncated,
    }


@mcp.tool()
def invoice_status(
    number: Annotated[str, "Invoice number, e.g. '2026-0042'"],
) -> dict:
    """Return the status and payment details for a single invoice number.

    Includes status, amounts, any matched payment (masked), and a human-readable
    explanation of why the invoice is still open if it is.
    """
    number = str(number).strip()
    if not number:
        return {"error": "Invoice number is required."}

    try:
        inv = Invoice.objects.select_related("customer").get(number=number)
    except Invoice.DoesNotExist:
        return {"error": f"Invoice '{number}' not found."}
    except Invoice.MultipleObjectsReturned:
        # Duplicate numbers exist in the import data
        inv = Invoice.objects.filter(number=number).order_by("-issue_date").first()

    payments = list(
        inv.payments.values("booking_date", "amount", "match_method")
    )
    masked_payments = [
        {
            "booking_date": str(p["booking_date"]),
            "amount": _d(p["amount"]),
            "match_method": p["match_method"],
        }
        for p in payments[:MAX_ROWS]
    ]

    why_open = None
    if inv.status == "open":
        if not payments:
            why_open = "No matching payment found."
        elif inv.status == "open":
            why_open = "Payments found but invoice not yet marked paid."
    elif inv.status == "paid_wrong_amount":
        why_open = "Payment received but the amount does not match the invoice total."

    return {
        "number": inv.number,
        "status": inv.status,
        "issue_date": str(inv.issue_date),
        "amount_excl": _d(inv.amount_excl),
        "vat": _d(inv.vat),
        "total": _d(inv.total),
        "payments": masked_payments,
        "payment_count": len(payments),
        "why_open": why_open,
    }


@mcp.tool()
def expiring_accounts(
    within_days: Annotated[int, "Look ahead this many days (1–365)"] = 30,
) -> dict:
    """List active accounts expiring within within_days days.

    Also returns the count of active accounts already past their end date.
    Results are capped at 50 rows.
    """
    within_days = max(1, min(365, int(within_days)))
    today = _today()
    end = today + timedelta(days=within_days)

    expiring_qs = (
        Account.objects.filter(active=True, end_date__gte=today, end_date__lte=end)
        .select_related("customer", "product")
        .order_by("end_date")
    )
    overdue_count = Account.objects.filter(active=True, end_date__lt=today).count()
    total_expiring = expiring_qs.count()

    rows = []
    for acc in expiring_qs[:MAX_ROWS]:
        rows.append({
            "customer": _mask_name(acc.customer.name if acc.customer else ""),
            "product": str(acc.product) if acc.product else "unknown",
            "end_date": str(acc.end_date),
            "days_left": (acc.end_date - today).days,
        })

    return {
        "expiring": rows,
        "expiring_count": total_expiring,
        "already_overdue_count": overdue_count,
        "truncated": total_expiring > MAX_ROWS,
    }


@mcp.tool()
def orders_summary(
    from_date: Annotated[str, "Start date ISO format YYYY-MM-DD"],
    to_date: Annotated[str, "End date ISO format YYYY-MM-DD (inclusive)"],
) -> dict:
    """Revenue and order count per product and per country for a date range.

    Revenue is split by VAT treatment: standard (21%), reverse charge (0%), and
    outside EU (0%).  Useful for understanding which markets generate revenue.
    """
    try:
        d_from = date.fromisoformat(from_date)
        d_to = date.fromisoformat(to_date)
    except (ValueError, TypeError):
        return {"error": "Dates must be ISO format YYYY-MM-DD."}
    if d_from > d_to:
        return {"error": "from_date must be on or before to_date."}
    if (d_to - d_from).days > 3 * 365:
        return {"error": "Date range must not exceed 3 years."}

    qs = Order.objects.filter(order_date__range=(d_from, d_to))

    # Per product
    by_product = list(
        qs.values("product__name")
        .annotate(
            count=Count("id"),
            revenue_excl=Sum("price_excl"),
        )
        .order_by("-revenue_excl")[:MAX_ROWS]
    )

    # Per country (top 20)
    by_country = list(
        qs.values("country")
        .annotate(count=Count("id"), revenue_excl=Sum("price_excl"))
        .order_by("-revenue_excl")[:20]
    )

    # VAT treatment breakdown
    vat_breakdown = {
        "standard_21pct": {
            "count": qs.filter(vat_rate=Decimal("21.00")).count(),
            "revenue_excl": _d(qs.filter(vat_rate=Decimal("21.00")).aggregate(s=Sum("price_excl"))["s"] or 0),
        },
        "reverse_charge": {
            "count": qs.filter(reverse_charge=True).count(),
            "revenue_excl": _d(qs.filter(reverse_charge=True).aggregate(s=Sum("price_excl"))["s"] or 0),
        },
        "zero_outside_eu": {
            "count": qs.filter(vat_rate=Decimal("0.00"), reverse_charge=False).count(),
            "revenue_excl": _d(qs.filter(vat_rate=Decimal("0.00"), reverse_charge=False).aggregate(s=Sum("price_excl"))["s"] or 0),
        },
    }

    return {
        "from_date": str(d_from),
        "to_date": str(d_to),
        "total_orders": qs.count(),
        "total_revenue_excl": _d(qs.aggregate(s=Sum("price_excl"))["s"] or 0),
        "by_product": [
            {
                "product": r["product__name"] or "unknown",
                "count": r["count"],
                "revenue_excl": _d(r["revenue_excl"] or 0),
            }
            for r in by_product
        ],
        "by_country": [
            {
                "country": r["country"] or "unknown",
                "count": r["count"],
                "revenue_excl": _d(r["revenue_excl"] or 0),
            }
            for r in by_country
        ],
        "vat_breakdown": vat_breakdown,
    }


@mcp.tool()
def unmatched_payments_summary() -> dict:
    """Count of incoming payments that have not been matched to an invoice.

    Groups by whether the payment has a message (which helps manual matching) and
    lists the most common reasons payments stay unmatched.  Never returns bank
    account numbers or raw payment messages.
    """
    unmatched = Payment.objects.filter(matched_invoice__isnull=True)
    total = unmatched.count()
    with_message = unmatched.exclude(message="").count()
    without_message = total - with_message

    # Approximate "confidence buckets" based on message content:
    # - has an invoice-number pattern → likely high confidence once reviewed
    # - has a name but no invoice number → medium
    # - blank message → low
    import re
    inv_re = re.compile(r"\d{4}-\d{4}")
    high_conf = sum(1 for p in unmatched.only("message") if inv_re.search(p.message or ""))
    low_conf = without_message
    mid_conf = total - high_conf - low_conf

    reasons = []
    if low_conf:
        reasons.append({"reason": "No payment message (blank reference)", "count": low_conf})
    if mid_conf:
        reasons.append({"reason": "Message present but no invoice number pattern found", "count": mid_conf})
    if high_conf:
        reasons.append({"reason": "Invoice number pattern in message — likely matched on next import run", "count": high_conf})

    return {
        "total_unmatched": total,
        "with_message": with_message,
        "without_message": without_message,
        "confidence_buckets": {
            "high_message_has_invoice_nr": high_conf,
            "medium_message_no_invoice_nr": mid_conf,
            "low_no_message": low_conf,
        },
        "top_reasons": reasons,
    }


@mcp.tool()
def import_issues_summary() -> dict:
    """Count of unresolved import issues grouped by severity, field and problem.

    Useful for prioritising what data to clean up.  Returns up to 50 rows.
    """
    qs = ImportIssue.objects.filter(resolved=False)
    total = qs.count()

    by_severity = dict(
        qs.values("severity").annotate(n=Count("id")).values_list("severity", "n")
    )

    by_problem = list(
        qs.values("field", "problem", "severity")
        .annotate(n=Count("id"))
        .order_by("-n")[:MAX_ROWS]
    )

    truncated = qs.values("field", "problem", "severity").distinct().count() > MAX_ROWS

    return {
        "total_unresolved": total,
        "by_severity": by_severity,
        "top_problems": [
            {
                "field": r["field"],
                "problem": r["problem"],
                "severity": r["severity"],
                "count": r["n"],
            }
            for r in by_problem
        ],
        "truncated": truncated,
    }


@mcp.tool()
def search_courses(
    query: Annotated[str, "Title search string (1–100 characters)"],
    level: Annotated[str | None, "Filter by level: beginner, intermediate, advanced"] = None,
    limit: Annotated[int, "Maximum rows (1–50)"] = 10,
) -> dict:
    """Search the course catalogue by title keyword, optionally filtered by level.

    Returns title, level, status (draft/live/archived), video count and duration.
    Results are capped at 50 rows.
    """
    query = str(query or "").strip()[:100]
    if not query:
        return {"error": "Query string is required."}
    limit = max(1, min(MAX_ROWS, int(limit)))

    VALID_LEVELS = {"beginner", "intermediate", "advanced"}
    qs = Course.objects.filter(title__icontains=query)
    if level is not None:
        level_clean = str(level).strip().lower()
        if level_clean not in VALID_LEVELS:
            return {"error": f"level must be one of: {', '.join(sorted(VALID_LEVELS))}"}
        qs = qs.filter(level=level_clean)

    total = qs.count()
    rows = [
        {
            "title": c.title,
            "level": c.level,
            "status": c.status,
            "video_count": c.video_count,
            "duration_minutes": c.duration_minutes,
            "published": str(c.published) if c.published else None,
        }
        for c in qs.order_by("title")[:limit]
    ]

    return {
        "courses": rows,
        "total_matching": total,
        "truncated": total > limit,
    }


@mcp.tool()
def vat_calculator(
    country: Annotated[str, "ISO 2-letter country code, e.g. 'DE', 'BE', 'US'"],
    is_company: Annotated[bool, "True if the buyer is a company"],
    has_vat_number: Annotated[bool, "True if the buyer provided a VAT number"],
    amount_excl: Annotated[str, "Amount excl. VAT as a decimal string, e.g. '149.00'"],
) -> dict:
    """Calculate VAT for a sale using LoopCasts' Belgian VAT rules.

    Uses the same logic as the order form.  Returns VAT rate, VAT amount, total,
    and whether reverse charge applies.
    """
    country = str(country).strip().upper()[:2]
    if not country.isalpha():
        return {"error": "country must be a 2-letter ISO code."}
    try:
        amount = Decimal(str(amount_excl).replace(",", "."))
        if amount <= 0:
            raise ValueError
    except (ValueError, Exception):
        return {"error": "amount_excl must be a positive decimal number."}

    # Simulate a VAT number string for the vat function
    vat_number = "XX000000000" if has_vat_number else ""
    result = calculate_vat(amount, country, vat_number, is_company=is_company)

    return {
        "country": country,
        "in_eu": country in EU_COUNTRIES,
        "amount_excl": _d(result.price_excl),
        "vat_rate": _d(result.vat_rate),
        "vat_amount": _d(result.vat_amount),
        "total": _d(result.total),
        "reverse_charge": result.reverse_charge,
        "note": (
            "Reverse charge: buyer accounts for VAT in their country."
            if result.reverse_charge
            else None
        ),
    }


@mcp.tool()
def data_quality_report() -> dict:
    """Return a summary of known data quality issues.

    Checks: invoice number gaps and duplicates, public Vimeo videos, newsletter
    contacts that are unsubscribed but still on the send list, and import
    discounts that are claimed but cannot be verified.
    """
    numbers = list(Invoice.objects.values_list("number", flat=True))
    regular = [n for n in numbers if NUMBER_RE.match(n)]
    gaps, duplicates = find_gaps_and_duplicates(regular)

    public_videos = Video.objects.exclude(privacy="disable").count()
    unsubscribed_on_list = NewsletterContact.objects.filter(
        consent_status="unsubscribed", on_send_list=True
    ).count()
    unverified_discounts = Order.objects.filter(discount_status="claimed_unverified").count()
    open_import_issues = ImportIssue.objects.filter(resolved=False).count()

    return {
        "invoice_number_gaps": gaps,
        "invoice_number_duplicates": duplicates,
        "public_vimeo_videos": public_videos,
        "unsubscribed_contacts_still_on_send_list": unsubscribed_on_list,
        "discounts_claimed_not_verified": unverified_discounts,
        "open_import_issues": open_import_issues,
        "summary": (
            f"{len(gaps)} invoice gap(s), {len(duplicates)} duplicate(s); "
            f"{public_videos} public video(s); "
            f"{unsubscribed_on_list} unsubscribed contact(s) on send list; "
            f"{unverified_discounts} unverified discount(s); "
            f"{open_import_issues} open import issue(s)."
        ),
    }


# ---------------------------------------------------------------------------
# Resources
# ---------------------------------------------------------------------------

@mcp.resource("loopcasts://vat-rules")
def vat_rules_resource() -> str:
    """The VAT rules applied by LoopCasts (Belgian seller)."""
    eu = sorted(EU_COUNTRIES)
    lines = [
        "# LoopCasts VAT Rules (Belgian Seller)",
        "",
        "Seller country: BE (Belgium)",
        "Standard rate: 21%",
        "",
        "## Rules",
        "- Belgium (BE): always 21%, regardless of company status.",
        "- Other EU country + company + valid VAT number: 0% with reverse charge.",
        "- Other EU country + private person (or company without VAT number): 21%.",
        "- Outside EU: 0%, no reverse charge.",
        "",
        f"## EU Countries ({len(eu)})",
        ", ".join(eu),
    ]
    return "\n".join(lines)


@mcp.resource("loopcasts://glossary")
def glossary_resource() -> str:
    """Key terms and abbreviations used in the LoopCasts Admin project."""
    return """# LoopCasts Admin Glossary

**MCP** – Model Context Protocol.  An open standard that lets AI assistants call tools
to read structured data from an external service.  The MCP server exposes Django ORM
queries as named tools; the AI calls them like function calls and gets JSON back.

**Tool** – A named, typed function exposed via MCP.  The AI sees the function name,
description and parameter schema; it decides when and how to call it.

**Order** – A purchase of one of the four products.  Created via the web form or
imported from the order spreadsheets.

**Invoice** – A PDF/register entry linked to an order.  Identified by a number such as
2026-0042.  Status: open, paid, paid_wrong_amount, cancelled.

**Account** – A subscription period on the website.  An account has a start_date,
end_date, and an active flag.  Imported from the users spreadsheet.

**Payment** – A bank transaction imported from KBC CSV exports.  Matched to an invoice
by reference number, amount+name, or manually.  Unmatched payments need human review.

**Discount** – A promotional code (e.g. BLACKFRIDAY, SUMMER26).  Web orders: code
applied and confirmed at checkout (discount_status=applied_known).  Imported orders:
code found in the remark (discount_status=claimed_unverified) until verified against
the invoice register.

**Reverse charge** – EU B2B VAT mechanism: the buyer accounts for VAT in their own
country; the seller invoices at 0%.

**ImportIssue** – A data problem found during import that cannot be fixed automatically.
Requires human review.  Has a severity (info / warning / error) and a resolved flag.

**Legacy reference** – A key of the form "orders2026:42" that makes imports idempotent:
re-running an import updates the row instead of creating a duplicate.

**DEMO_MODE** – Environment flag that disables real imports on the public demo server.
The demo runs on entirely fake data.
"""


# ---------------------------------------------------------------------------
# Entry point (stdio transport)
# ---------------------------------------------------------------------------

from mcp_server import write_tools  # noqa: E402

write_tools.register(mcp)

if __name__ == "__main__":
    mcp.run()
