from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.urls import reverse

from apps.accounts.models import Account
from apps.billing import reminders
from apps.billing.models import Invoice, Payment, Reminder
from apps.customers.models import Customer
from apps.orders.models import Product

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 1)
KEY = "test-key-123"


@pytest.fixture(autouse=True)
def config(settings):
    settings.N8N_API_KEY = KEY
    settings.REMINDERS_LIVE = False
    settings.REMINDERS_TEST_EMAIL = "tester@example.org"
    settings.REMINDERS_DAILY_CAP = 20


def invoice(number, days_old, email="c@example.com", status="open", **kw):
    cust, _ = Customer.objects.get_or_create(email=email)
    return Invoice.objects.create(number=number, customer=cust, issue_date=TODAY - timedelta(days=days_old),
                                  amount_excl=Decimal("149.00"), vat=Decimal("31.29"), total=Decimal("180.29"), status=status, **kw)


def due_numbers(today=TODAY):
    return [i.number for i in reminders.invoices_due(today)]


def test_only_open_invoices_older_than_30_days_not_on_hold():
    invoice("2026-0001", 45)
    invoice("2026-0002", 10)                                # too recent
    invoice("2026-0003", 45, status="paid_wrong_amount")    # a person decides
    invoice("2026-0004", 45, reminders_on_hold=True)        # dispute
    invoice("M26-01-001", 60, email="m@example.com")        # monthly invoices count too
    assert due_numbers() == ["M26-01-001", "2026-0001"]


def test_two_reminders_14_days_apart_then_personal_follow_up():
    inv = invoice("2026-0001", 45)
    reminders.record("invoice", inv.pk, TODAY)
    assert due_numbers() == [] and due_numbers(TODAY + timedelta(days=13)) == []
    later = TODAY + timedelta(days=14)
    assert due_numbers(later) == ["2026-0001"]
    reminders.record("invoice", inv.pk, later)
    assert Reminder.objects.get(number=2).invoice == inv
    much_later = later + timedelta(days=30)
    assert due_numbers(much_later) == []                     # third reminder is never automatic
    assert list(reminders.needs_follow_up(much_later)) == [inv]


def test_record_is_idempotent():
    inv = invoice("2026-0001", 45)
    r1, created1 = reminders.record("invoice", inv.pk, TODAY)
    r2, created2 = reminders.record("invoice", inv.pk, TODAY)
    assert created1 and not created2 and r1 == r2 and Reminder.objects.count() == 1 and r1.test_mode


def test_candidate_payment_waiting_for_review_blocks_reminder():
    invoice("2026-0001", 45)
    Payment.objects.create(booking_date=TODAY - timedelta(days=3), amount=Decimal("180.29"), message="invoice 2026-0001")
    assert due_numbers() == []


def test_daily_cap(settings):
    settings.REMINDERS_DAILY_CAP = 2
    for n in range(1, 6):
        invoice(f"2026-000{n}", 40 + n, email=f"c{n}@example.com")
    assert len(due_numbers()) == 2


def make_account(code, days_left, email="r@example.com"):
    cust, _ = Customer.objects.get_or_create(email=email)
    return Account.objects.create(customer=cust, product=Product.objects.get(code=code), active=True,
                                  start_date=TODAY - timedelta(days=300), end_date=TODAY + timedelta(days=days_left))


def test_renewals_only_yearly_and_team_within_30_days_max_two_notices():
    yearly = make_account("yearly", 20)
    make_account("monthly", 20, email="m@example.com")      # monthly gets its own invoice, no renewal mail
    make_account("team", 45, email="t@example.com")         # not yet
    assert [a.pk for a in reminders.renewals_due(TODAY)] == [yearly.pk]
    reminders.record("renewal", yearly.pk, TODAY)
    assert reminders.renewals_due(TODAY) == []
    reminders.record("renewal", yearly.pk, TODAY + timedelta(days=14))
    assert yearly.pk not in [a.pk for a in reminders.renewals_due(TODAY + timedelta(days=15))]  # max 2 notices


def auth():
    return {"HTTP_AUTHORIZATION": f"Bearer {KEY}"}


def test_api_requires_key(client, settings):
    url = reverse("api_reminders_due")
    assert client.get(url).status_code == 401
    assert client.get(url, HTTP_AUTHORIZATION="Bearer wrong").status_code == 401
    settings.N8N_API_KEY = ""
    assert client.get(url, **auth()).status_code == 503


def test_api_due_then_record_then_second_run_is_empty(client):
    inv = invoice("2026-0001", 45, email="secret@example.com")
    with patch("apps.billing.api_n8n.timezone.localdate", return_value=TODAY):
        data = client.get(reverse("api_reminders_due"), **auth()).json()
        assert data["test_mode"] is True and data["counts"] == {"invoices": 1, "renewals": 0}
        item = data["invoices"][0]
        assert item["send_to"] == "tester@example.org"            # test mode: never the customer
        assert "secret@" not in str(data) and "s***@example.com" in item["test_note"]
        assert item["payment_reference"].startswith("+++") and "/order/pay/" in item["payment_url"]
        r = client.post(reverse("api_reminder_sent"), {"kind": "invoice", "id": inv.pk}, content_type="application/json", **auth())
        assert r.json() == {"recorded": True, "already_recorded": False, "reminder_number": 1}
        assert client.get(reverse("api_reminders_due"), **auth()).json()["counts"]["invoices"] == 0


def test_api_live_mode_sends_to_customer(client, settings):
    settings.REMINDERS_LIVE = True
    invoice("2026-0001", 45, email="real@example.com")
    with patch("apps.billing.api_n8n.timezone.localdate", return_value=TODAY):
        item = client.get(reverse("api_reminders_due"), **auth()).json()["invoices"][0]
    assert item["send_to"] == "real@example.com" and item["test_note"] == ""


def test_api_record_bad_input(client):
    url = reverse("api_reminder_sent")
    assert client.post(url, "nope", content_type="application/json", **auth()).status_code == 400
    assert client.post(url, {"kind": "invoice", "id": 999}, content_type="application/json", **auth()).status_code == 404
    assert client.post(url, {"kind": "other", "id": 1}, content_type="application/json", **auth()).status_code == 400


def test_expire_switches_off_all_but_emails_only_recently_ended(client, settings):
    settings.ACCOUNTS_EXPIRE_AUTOMATIC = True
    recent = make_account("yearly", -3, email="recent@example.com")      # ended 3 days ago
    old = make_account("yearly", -90, email="old@example.com")            # ended long ago
    still = make_account("yearly", 10, email="still@example.com")         # not ended
    renewed = make_account("yearly", -2, email="renewed@example.com")
    make_account("yearly", 300, email="renewed@example.com")              # same customer renewed
    with patch("apps.billing.api_n8n.timezone.localdate", return_value=TODAY):
        data = client.post(reverse("api_expire_accounts"), **auth()).json()
        again = client.post(reverse("api_expire_accounts"), **auth()).json()
    for a in (recent, old, still, renewed):
        a.refresh_from_db()
    assert (recent.active, old.active, still.active, renewed.active) == (False, False, True, False)
    assert data["deactivated"] == 3 and [e["account_id"] for e in data["emails"]] == [recent.pk]
    e = data["emails"][0]
    assert e["send_to"] == "tester@example.org" and "r***@example.com" in e["test_note"] and "?product=yearly" in e["renew_url"]
    assert again["deactivated"] == 0 and again["emails"] == []
    assert Reminder.objects.filter(kind="expired").count() == 1


def test_expire_respects_daily_cap_and_needs_key(client, settings):
    settings.ACCOUNTS_EXPIRE_AUTOMATIC = True
    settings.REMINDERS_DAILY_CAP = 1
    make_account("yearly", -1, email="a1@example.com")
    make_account("team", -2, email="a2@example.com")
    assert client.post(reverse("api_expire_accounts")).status_code == 401
    with patch("apps.billing.api_n8n.timezone.localdate", return_value=TODAY):
        data = client.post(reverse("api_expire_accounts"), **auth()).json()
    assert data["deactivated"] == 2 and len(data["emails"]) == 1


def test_expire_is_report_only_by_default(client, settings):
    settings.ACCOUNTS_EXPIRE_AUTOMATIC = False
    acc = make_account("yearly", -3, email="keep@example.com")
    with patch("apps.billing.api_n8n.timezone.localdate", return_value=TODAY):
        data = client.post(reverse("api_expire_accounts"), **auth()).json()
    acc.refresh_from_db()
    assert acc.active and data["emails"] == [] and "1 are past their end date" in data["deactivated"]
