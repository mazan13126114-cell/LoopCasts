"""Unsubscribe rules: replies in English and Dutch, the one-click link, and the list that may be mailed."""
import re
from email.utils import parseaddr

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.imports.importers.newsletter import UNSUB_WORDS

from .models import NewsletterContact, NewsletterReply

SALT = "loopcasts.newsletter-unsubscribe"
AUTO_SUBJECT = re.compile(
    r"^\s*(automatic reply|auto(matic)?[- ]?reply|out of (the )?office|afwezig|automatisch antwoord|autoreply|"
    r"undeliverable|undelivered|delivery status notification|mail delivery (failed|subsystem)|returned mail|"
    r"niet bestelbaar|onbestelbaar)", re.I)
AUTO_SENDER = re.compile(r"^(mailer-daemon|postmaster|no-?reply)@", re.I)


def unsubscribe(email, source, when=None):
    """Mark an address unsubscribed and off the send list. Creates a suppression entry for unknown addresses.
    Returns True when something changed."""
    email = (email or "").strip().lower()
    obj, created = NewsletterContact.objects.get_or_create(email=email, defaults={"source": source})
    if obj.consent_status == "unsubscribed" and not obj.on_send_list:
        return False
    obj.consent_status = "unsubscribed"
    obj.on_send_list = False
    obj.unsubscribed_at = obj.unsubscribed_at or (when or timezone.localdate())
    obj.save()
    return True


def classify(subject, text, sender):
    if AUTO_SENDER.match(sender) or AUTO_SUBJECT.match(subject or ""):
        return "ignored"
    return "unsubscribed" if UNSUB_WORDS.search(f"{subject}\n{text}") else "review"


@transaction.atomic
def handle_reply(message_id, from_header, subject, text, received_at=None):
    """Classify one reply. Returns (reply, confirm): confirm is True only the first time someone is unsubscribed."""
    sender = parseaddr(from_header or "")[1].strip().lower()
    message_id = (message_id or "").strip() or f"{sender}|{subject}|{received_at}"
    existing = NewsletterReply.objects.filter(message_id=message_id[:300]).first()
    if existing:
        return existing, False
    action = classify(subject or "", text or "", sender) if "@" in sender else "review"
    if received_at and timezone.is_naive(received_at):
        received_at = timezone.make_aware(received_at)
    when = timezone.localtime(received_at).date() if received_at else None
    changed = unsubscribe(sender, "unsubscribe reply", when) if action == "unsubscribed" else False
    reply = NewsletterReply.objects.create(
        message_id=message_id[:300], sender=sender if "@" in sender else "unknown@invalid", subject=(subject or "")[:300],
        snippet=(text or "")[:1000] if action == "review" else "", received_at=received_at, action=action)
    return reply, changed


def unsubscribe_token(email):
    return signing.dumps(email.strip().lower(), salt=SALT)


def unsubscribe_url(email):
    return settings.SITE_URL.rstrip("/") + reverse("newsletter_unsubscribe", kwargs={"token": unsubscribe_token(email)})


def email_from_token(token):
    try:
        return signing.loads(token, salt=SALT)  # no expiry: an unsubscribe link must keep working
    except signing.BadSignature:
        return None


def sendable_contacts():
    """The only list a newsletter may go to: on the send list and never unsubscribed."""
    return NewsletterContact.objects.filter(on_send_list=True).exclude(consent_status="unsubscribed").order_by("email")
