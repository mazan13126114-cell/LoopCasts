from datetime import date, timedelta
from decimal import Decimal
from unittest.mock import patch

import pytest
from django.urls import reverse

from apps.billing import bot
from apps.billing.models import Invoice
from apps.customers.models import Customer

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 1)
KEY = "bot-key"
ME = "424242"


@pytest.fixture(autouse=True)
def config(settings):
    settings.N8N_API_KEY = KEY
    settings.TELEGRAM_ALLOWED_CHAT_ID = ME


def make_invoice(number="2026-0001", days_old=45):
    cust, _ = Customer.objects.get_or_create(email="sofie@example.com", defaults={"name": "Sofie Peeters"})
    return Invoice.objects.create(number=number, customer=cust, customer_name_snapshot="Sofie Peeters",
                                  issue_date=TODAY - timedelta(days=days_old), amount_excl=Decimal("149.00"),
                                  vat=Decimal("31.29"), total=Decimal("180.29"), status="open")


def ask(client, text, chat_id=ME, key=KEY):
    with patch("apps.billing.api_n8n.timezone.localdate", return_value=TODAY):
        return client.post(reverse("api_telegram_bot"), {"chat_id": chat_id, "text": text},
                           content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {key}")


def test_help_for_unknown_and_empty():
    assert "/summary" in bot.handle("/help", TODAY) and "/summary" in bot.handle("hello", TODAY) and "/summary" in bot.handle("", TODAY)


def test_overdue_masks_names_and_never_shows_email():
    make_invoice()
    make_invoice("2026-0002", days_old=5)
    reply = bot.handle("/overdue", TODAY)
    assert "2026-0001" in reply and "2026-0002" not in reply
    assert "S***" in reply and "Sofie" not in reply and "@" not in reply


def test_invoice_status_and_bot_suffix():
    make_invoice()
    assert "Open" in bot.handle("/invoice 2026-0001", TODAY)
    assert "not found" in bot.handle("/invoice 2026-9999", TODAY)
    assert "Usage" in bot.handle("/invoice", TODAY)
    assert "Summary" in bot.handle("/summary@LoopCastsBot", TODAY)


def test_every_command_answers():
    make_invoice()
    for cmd in ("/summary", "/overdue", "/pending", "/expiring", "/followup"):
        assert bot.handle(cmd, TODAY)


def test_api_only_answers_my_chat(client, settings):
    assert ask(client, "/help").json()["reply"].startswith("LoopCasts bot")
    assert ask(client, "/help", chat_id="999").status_code == 403
    assert ask(client, "/help", key="wrong").status_code == 401
    settings.TELEGRAM_ALLOWED_CHAT_ID = ""
    assert ask(client, "/help").status_code == 403


def test_bot_changes_nothing(client):
    inv = make_invoice()
    for cmd in ("/summary", "/overdue", "/pending", "/expiring", "/followup", "/invoice 2026-0001"):
        ask(client, cmd)
    inv.refresh_from_db()
    assert inv.status == "open" and inv.reminders.count() == 0
