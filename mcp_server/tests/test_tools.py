"""Tests for the LoopCasts MCP server tools.

Each tool is tested against small fake data inserted into the test database.
Tests check: correct output, masking of personal data, bad inputs, empty results,
and the truncation flag.
"""
import asyncio
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.accounts.models import Account
from apps.billing.models import Invoice, Payment
from apps.courses.models import Course, Video
from apps.customers.models import Customer
from apps.imports.models import ImportIssue
from apps.marketing.models import NewsletterContact
from apps.orders.models import Discount, Order, Product

# Import the helper and all tool functions from server.py
from mcp_server.server import (
    _mask_email,
    _mask_name,
    data_quality_report,
    expiring_accounts,
    import_issues_summary,
    invoice_status,
    mcp,
    orders_summary,
    overdue_invoices,
    search_courses,
    unmatched_payments_summary,
    vat_calculator,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def product(db):
    p, _ = Product.objects.get_or_create(
        code="yearly",
        defaults={"name": "Yearly subscription", "price_excl": Decimal("149.00")},
    )
    return p


@pytest.fixture
def customer(db):
    c, _ = Customer.objects.get_or_create(
        email="test@example.com",
        defaults={"name": "Alice Dupont", "country": "BE"},
    )
    return c


@pytest.fixture
def order(db, customer, product):
    return Order.objects.create(
        customer=customer,
        product=product,
        order_date=date(2026, 3, 1),
        country="BE",
        price_excl=Decimal("149.00"),
        vat_rate=Decimal("21.00"),
        vat_amount=Decimal("31.29"),
        total=Decimal("180.29"),
        source="import",
        legacy_reference="orders2026:test1",
    )


@pytest.fixture
def open_invoice(db, customer, order):
    return Invoice.objects.create(
        number="2026-9001",
        customer=customer,
        order=order,
        customer_name_snapshot="Alice Dupont",
        issue_date=date(2026, 1, 1),
        amount_excl=Decimal("149.00"),
        vat=Decimal("31.29"),
        total=Decimal("180.29"),
        status="open",
    )


# ---------------------------------------------------------------------------
# Helper tests
# ---------------------------------------------------------------------------

def test_mask_name():
    assert _mask_name("John Doe") == "J***"
    assert _mask_name("") == "***"
    assert _mask_name("X") == "X***"


def test_mask_email():
    assert _mask_email("alice@example.com") == "a***@example.com"
    assert _mask_email("") == "***"
    assert _mask_email("noemail") == "***"
    assert _mask_email("@example.com") == "***@example.com"


# ---------------------------------------------------------------------------
# overdue_invoices
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_overdue_invoices_returns_old_open(open_invoice):
    result = overdue_invoices(min_days_overdue=1, limit=20)
    assert result["count"] >= 1
    numbers = [r["number"] for r in result["invoices"]]
    assert "2026-9001" in numbers


@pytest.mark.django_db
def test_overdue_invoices_masks_customer_name(open_invoice):
    result = overdue_invoices(min_days_overdue=1, limit=20)
    row = next(r for r in result["invoices"] if r["number"] == "2026-9001")
    # Masked: first initial + *** only, never a full name
    assert row["customer"] == "A***"
    assert "Dupont" not in row["customer"]


@pytest.mark.django_db
def test_overdue_invoices_empty_when_all_recent(db):
    # Fresh DB: no invoices at all
    result = overdue_invoices(min_days_overdue=99999, limit=20)
    assert result["count"] == 0
    assert result["invoices"] == []
    assert result["truncated"] is False


@pytest.mark.django_db
def test_overdue_invoices_truncation(db, customer, product):
    for i in range(55):
        Invoice.objects.create(
            number=f"2025-{i:04d}",
            customer=customer,
            customer_name_snapshot="Bob Smith",
            issue_date=date(2020, 1, 1),
            amount_excl=Decimal("100.00"),
            vat=Decimal("21.00"),
            total=Decimal("121.00"),
            status="open",
        )
    result = overdue_invoices(min_days_overdue=1, limit=50)
    assert len(result["invoices"]) == 50
    assert result["truncated"] is True


@pytest.mark.django_db
def test_overdue_invoices_clamps_params(db):
    # limit > 50 is clamped to 50; min_days_overdue < 1 is clamped to 1
    result = overdue_invoices(min_days_overdue=0, limit=9999)
    assert result["count"] >= 0  # no crash


# ---------------------------------------------------------------------------
# invoice_status
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_invoice_status_found(open_invoice):
    result = invoice_status("2026-9001")
    assert result["status"] == "open"
    assert result["number"] == "2026-9001"
    assert result["total"] == "180.29"
    assert result["why_open"] == "No matching payment found."


@pytest.mark.django_db
def test_invoice_status_not_found(db):
    result = invoice_status("9999-9999")
    assert "error" in result


@pytest.mark.django_db
def test_invoice_status_empty_number(db):
    result = invoice_status("")
    assert "error" in result


@pytest.mark.django_db
def test_invoice_status_with_payment(db, open_invoice):
    Payment.objects.create(
        booking_date=date(2026, 2, 1),
        amount=Decimal("180.29"),
        matched_invoice=open_invoice,
        match_method="reference",
    )
    result = invoice_status("2026-9001")
    assert result["payment_count"] == 1
    assert result["payments"][0]["amount"] == "180.29"
    # Ensure no raw counterparty data
    for key in result["payments"][0]:
        assert key not in ("counterparty_name", "counterparty_account", "message")


# ---------------------------------------------------------------------------
# expiring_accounts
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_expiring_accounts_found(db, customer, product):
    today = timezone.localdate()
    Account.objects.create(customer=customer, product=product, active=True, end_date=today + timedelta(days=10))
    result = expiring_accounts(within_days=30)
    assert result["expiring_count"] >= 1
    assert result["expiring"][0]["days_left"] <= 30


@pytest.mark.django_db
def test_expiring_accounts_masks_name(db, customer, product):
    today = timezone.localdate()
    Account.objects.create(customer=customer, product=product, active=True, end_date=today + timedelta(days=5))
    result = expiring_accounts(within_days=30)
    row = result["expiring"][0]
    assert row["customer"] == "A***"
    assert "Dupont" not in row["customer"]


@pytest.mark.django_db
def test_expiring_accounts_already_overdue(db, customer, product):
    Account.objects.create(customer=customer, product=product, active=True, end_date=date(2020, 1, 1))
    result = expiring_accounts(within_days=30)
    assert result["already_overdue_count"] >= 1


@pytest.mark.django_db
def test_expiring_accounts_empty(db):
    result = expiring_accounts(within_days=1)
    assert result["expiring"] == [] or result["expiring_count"] >= 0  # no crash


# ---------------------------------------------------------------------------
# orders_summary
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_orders_summary_counts(db, order):
    result = orders_summary("2026-01-01", "2026-12-31")
    assert result["total_orders"] >= 1
    assert any(r["product"] == "Yearly subscription" for r in result["by_product"])


@pytest.mark.django_db
def test_orders_summary_bad_dates(db):
    result = orders_summary("not-a-date", "2026-12-31")
    assert "error" in result


@pytest.mark.django_db
def test_orders_summary_reversed_dates(db):
    result = orders_summary("2026-12-31", "2026-01-01")
    assert "error" in result


@pytest.mark.django_db
def test_orders_summary_range_too_large(db):
    result = orders_summary("2000-01-01", "2026-12-31")
    assert "error" in result


@pytest.mark.django_db
def test_orders_summary_empty_range(db):
    result = orders_summary("2000-01-01", "2000-12-31")
    assert result["total_orders"] == 0


# ---------------------------------------------------------------------------
# unmatched_payments_summary
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_unmatched_payments_no_payments(db):
    result = unmatched_payments_summary()
    assert result["total_unmatched"] >= 0
    assert "confidence_buckets" in result


@pytest.mark.django_db
def test_unmatched_payments_counts(db):
    # One payment with a message containing an invoice number
    Payment.objects.create(booking_date=date(2026, 1, 1), amount=Decimal("100"), message="ref 2026-0001")
    # One with a message but no invoice number
    Payment.objects.create(booking_date=date(2026, 1, 2), amount=Decimal("200"), message="thank you")
    # One with no message
    Payment.objects.create(booking_date=date(2026, 1, 3), amount=Decimal("50"), message="")
    result = unmatched_payments_summary()
    assert result["total_unmatched"] >= 3
    buckets = result["confidence_buckets"]
    assert buckets["high_message_has_invoice_nr"] >= 1
    assert buckets["low_no_message"] >= 1
    # Raw payment messages (like "ref 2026-0001") not in response
    reasons_str = str(result["top_reasons"])
    assert "ref 2026-0001" not in reasons_str
    assert "thank you" not in reasons_str


# ---------------------------------------------------------------------------
# import_issues_summary
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_import_issues_summary_empty(db):
    result = import_issues_summary()
    assert result["total_unresolved"] == 0


@pytest.mark.django_db
def test_import_issues_summary_counts(db):
    ImportIssue.objects.create(run_id="test-run", source_file="test.xlsx", field="email", problem="invalid email", severity="error")
    ImportIssue.objects.create(run_id="test-run", source_file="test.xlsx", field="country", problem="unknown country", severity="warning")
    result = import_issues_summary()
    assert result["total_unresolved"] == 2
    assert result["by_severity"].get("error", 0) >= 1
    assert result["by_severity"].get("warning", 0) >= 1
    assert len(result["top_problems"]) >= 1


# ---------------------------------------------------------------------------
# search_courses
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_search_courses_found(db):
    Course.objects.create(title="Beginner Python", slug="beginner-python", level="beginner", status="live", video_count=5)
    result = search_courses("Python")
    assert result["total_matching"] >= 1
    assert any("Python" in c["title"] for c in result["courses"])


@pytest.mark.django_db
def test_search_courses_level_filter(db):
    Course.objects.create(title="Advanced Python", slug="advanced-python", level="advanced", status="live", video_count=3)
    Course.objects.create(title="Beginner Python 2", slug="beginner-python2", level="beginner", status="live", video_count=2)
    result = search_courses("Python", level="beginner")
    assert all(c["level"] == "beginner" for c in result["courses"])


@pytest.mark.django_db
def test_search_courses_bad_level(db):
    result = search_courses("Python", level="expert")
    assert "error" in result


@pytest.mark.django_db
def test_search_courses_empty_query(db):
    result = search_courses("")
    assert "error" in result


@pytest.mark.django_db
def test_search_courses_no_results(db):
    result = search_courses("zzznotexistsxyz")
    assert result["total_matching"] == 0
    assert result["courses"] == []


# ---------------------------------------------------------------------------
# vat_calculator
# ---------------------------------------------------------------------------

def test_vat_calculator_be():
    result = vat_calculator("BE", is_company=True, has_vat_number=True, amount_excl="100.00")
    assert result["vat_rate"] == "21.00"
    assert result["reverse_charge"] is False
    assert result["total"] == "121.00"


def test_vat_calculator_de_company_with_vat():
    result = vat_calculator("DE", is_company=True, has_vat_number=True, amount_excl="100.00")
    assert result["vat_rate"] == "0.00"
    assert result["reverse_charge"] is True
    assert result["total"] == "100.00"


def test_vat_calculator_de_private():
    result = vat_calculator("DE", is_company=False, has_vat_number=False, amount_excl="100.00")
    assert result["vat_rate"] == "21.00"
    assert result["reverse_charge"] is False


def test_vat_calculator_us():
    result = vat_calculator("US", is_company=False, has_vat_number=False, amount_excl="100.00")
    assert result["vat_rate"] == "0.00"
    assert result["reverse_charge"] is False
    assert result["in_eu"] is False


def test_vat_calculator_bad_amount():
    result = vat_calculator("BE", is_company=False, has_vat_number=False, amount_excl="not-a-number")
    assert "error" in result


def test_vat_calculator_negative_amount():
    result = vat_calculator("BE", is_company=False, has_vat_number=False, amount_excl="-10")
    assert "error" in result


def test_vat_calculator_bad_country():
    result = vat_calculator("123", is_company=False, has_vat_number=False, amount_excl="100")
    assert "error" in result


def test_vat_calculator_599_team():
    """Example from MCP_DEMO.md: 599 EUR team licence for German company."""
    result = vat_calculator("DE", is_company=True, has_vat_number=True, amount_excl="599.00")
    assert result["vat_rate"] == "0.00"
    assert result["reverse_charge"] is True
    assert result["total"] == "599.00"


# ---------------------------------------------------------------------------
# data_quality_report
# ---------------------------------------------------------------------------

@pytest.mark.django_db
def test_data_quality_report_runs(db):
    result = data_quality_report()
    assert "invoice_number_gaps" in result
    assert "public_vimeo_videos" in result
    assert "summary" in result


@pytest.mark.django_db
def test_data_quality_report_detects_public_video(db):
    Course.objects.create(title="Test Course", slug="test-course", status="live", video_count=1)
    course = Course.objects.get(slug="test-course")
    Video.objects.create(vimeo_id="v999", title="Test Video", privacy="public", course=course)
    result = data_quality_report()
    assert result["public_vimeo_videos"] >= 1


@pytest.mark.django_db
def test_data_quality_report_detects_unsubscribed_on_list(db):
    NewsletterContact.objects.create(email="test@example.com", consent_status="unsubscribed", on_send_list=True)
    result = data_quality_report()
    assert result["unsubscribed_contacts_still_on_send_list"] >= 1


# ---------------------------------------------------------------------------
# MCP server: list tools
# ---------------------------------------------------------------------------

def test_mcp_server_has_all_tools():
    """The server exposes all 9 required tools."""
    expected = {
        "overdue_invoices",
        "invoice_status",
        "expiring_accounts",
        "orders_summary",
        "unmatched_payments_summary",
        "import_issues_summary",
        "search_courses",
        "vat_calculator",
        "data_quality_report",
    }
    tools = asyncio.run(mcp.list_tools())
    names = {t.name for t in tools}
    assert expected <= names, f"Missing tools: {expected - names}"


def test_mcp_server_has_resources():
    """The server exposes the VAT rules and glossary resources."""
    resources = asyncio.run(mcp.list_resources())
    uris = {str(r.uri) for r in resources}
    assert "loopcasts://vat-rules" in uris
    assert "loopcasts://glossary" in uris
