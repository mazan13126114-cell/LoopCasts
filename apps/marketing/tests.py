import pytest
from django.urls import reverse

from apps.marketing import services
from apps.marketing.models import NewsletterContact, NewsletterReply

pytestmark = pytest.mark.django_db
KEY = "nl-key"


@pytest.fixture(autouse=True)
def key(settings):
    settings.N8N_API_KEY = KEY


def reply(client, frm, subject, text, mid):
    return client.post(reverse("api_newsletter_reply"), {"message_id": mid, "from": frm, "subject": subject, "text": text,
                                                         "date": "2026-12-28T09:00:00Z"},
                       content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {KEY}").json()


def test_ten_fake_replies_from_the_design_doc(client):
    NewsletterContact.objects.create(email="en1@example.com", on_send_list=True)
    cases = [
        ("Ann <en1@example.com>", "Re: LoopCasts weekly", "Please unsubscribe me", "unsubscribed"),
        ("en2@example.com", "Re: newsletter", "remove me from this list", "unsubscribed"),
        ("en3@example.com", "Re: newsletter", "I want to opt out", "unsubscribed"),
        ("en4@example.com", "Re: newsletter", "Please stop sending these", "unsubscribed"),
        ("en5@example.com", "Unsubscribe", "", "unsubscribed"),
        ("nl1@example.com", "Re: nieuwsbrief", "Graag uitschrijven aub", "unsubscribed"),
        ("nl2@example.com", "Re: nieuwsbrief", "Verwijder mij van de lijst", "unsubscribed"),
        ("nl3@example.com", "Re: nieuwsbrief", "Ik wil geen mails meer", "unsubscribed"),
        ("ooo@example.com", "Automatic reply: LoopCasts weekly", "I am out of office until Monday, then stop by", "ignored"),
        ("q@example.com", "Re: newsletter", "Great course, when is the next one?", "review"),
    ]
    for i, (frm, subj, text, expected) in enumerate(cases):
        assert reply(client, frm, subj, text, f"<m{i}@x>")["action"] == expected, frm
    assert NewsletterContact.objects.filter(consent_status="unsubscribed").count() == 8
    assert not NewsletterContact.objects.get(email="en1@example.com").on_send_list
    assert NewsletterReply.objects.get(action="review").snippet and not NewsletterReply.objects.get(sender="en2@example.com").snippet
    # running the workflow again changes nothing and sends no second confirmation
    again = reply(client, "Ann <en1@example.com>", "Re: LoopCasts weekly", "Please unsubscribe me", "<m0@x>")
    assert again == {"action": "unsubscribed", "send_confirmation": False, "confirm_to": "", "confirmations": []}
    assert NewsletterReply.objects.count() == 10


def test_confirmation_only_the_first_time(client):
    first = reply(client, "a@example.com", "Re", "unsubscribe", "<1@x>")
    second = reply(client, "a@example.com", "Re", "unsubscribe please", "<2@x>")
    assert first["send_confirmation"] and first["confirmations"] == [{"to": "a@example.com"}]
    assert not second["send_confirmation"]


def test_reply_api_needs_key(client):
    assert client.post(reverse("api_newsletter_reply"), {}, content_type="application/json").status_code == 401


def test_one_click_link_and_export_respects_suppression(client, admin_client):
    NewsletterContact.objects.create(email="keep@example.com", on_send_list=True)
    NewsletterContact.objects.create(email="leave@example.com", on_send_list=True)
    NewsletterContact.objects.create(email="gone@example.com", on_send_list=True, consent_status="unsubscribed")
    url = reverse("newsletter_unsubscribe", args=[services.unsubscribe_token("leave@example.com")])
    assert client.get(url).status_code == 200
    assert NewsletterContact.objects.get(email="leave@example.com").consent_status != "unsubscribed"  # GET changes nothing
    client.post(url)
    assert NewsletterContact.objects.get(email="leave@example.com").consent_status == "unsubscribed"
    assert client.get(reverse("newsletter_unsubscribe", args=["forged"])).status_code == 404
    csv = admin_client.get(reverse("newsletter_export")).content.decode()
    assert "keep@example.com" in csv and "leave@example.com" not in csv and "gone@example.com" not in csv
    assert "/newsletter/unsubscribe/" in csv
    assert client.get(reverse("newsletter_export")).status_code == 302  # staff only



def test_sqlite_waits_for_locks_instead_of_failing():
    from django.conf import settings as dj
    opts = dj.DATABASES["default"].get("OPTIONS", {})
    if dj.DATABASES["default"]["ENGINE"].endswith("sqlite3"):
        assert opts.get("transaction_mode") == "IMMEDIATE" and opts.get("timeout", 0) >= 10
