"""Import of the newsletter master list and the unsubscribe replies (3f). Addresses never go into reports or console output."""
import re
from collections import Counter
from datetime import date, datetime
from email import message_from_binary_file, policy
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import openpyxl

from apps.customers.models import Customer
from apps.marketing.models import NewsletterContact

from ..columns import pick, resolve_columns
from ..common import IssueLog, clean_email, parse_date

LIST_FILE = "Marketing/newsletter list MASTER.xlsx"
EML_DIR = "Mail exports/yasmine-inbox (unsubscribe replies)"
UNSUB_WORDS = re.compile(
    r"unsubscribe|opt[- ]?out|remove me|take me off|no longer|stop|afmeld|uitschrij|verwijder|schrap|niet meer|geen (?:nieuws|mail)", re.I
)
BRUSSELS = ZoneInfo("Europe/Brussels")


def read_list(path, log, stats):
    """Return {email: {first_name, added, sent}} after removing duplicates (merging their data)."""
    ws = openpyxl.load_workbook(path, data_only=True, read_only=True)["list"]
    merged = {}
    rows = ws.iter_rows(values_only=True)
    cols = resolve_columns("newsletter", list(next(rows, ())), f"{Path(path).name}, sheet 'list'")
    for rownum, row in enumerate(rows, start=2):
        raw_email, first, added, sent = (pick(row, cols[c]) for c in ("email", "first_name", "added", "sent"))
        if raw_email in (None, ""):
            continue
        stats["list_rows"] += 1
        email = clean_email(raw_email)
        if not email:
            stats["list_invalid_email"] += 1
            log.add(rownum, "email", "", "email not valid; row skipped", "error")
            continue
        if email != str(raw_email).strip().lower():
            stats["list_emails_cleaned"] += 1
        added_d = added.date() if isinstance(added, datetime) else parse_date(added)
        item = merged.get(email)
        if item is None:
            merged[email] = {"first_name": str(first or "").strip(), "added": added_d, "sent": bool(str(sent or "").strip())}
        else:
            stats["list_duplicates_removed"] += 1
            if not item["first_name"] and first:
                item["first_name"] = str(first).strip()
            if added_d and (item["added"] is None or added_d < item["added"]):
                item["added"] = added_d
            item["sent"] = item["sent"] or bool(str(sent or "").strip())
    stats["list_distinct"] = len(merged)
    return merged


def read_unsubscribes(folder, stats):
    """Return {email: date} from the .eml files (sender and date only; earliest date wins)."""
    out = {}
    for path in sorted(Path(folder).glob("*.eml")):
        stats["eml_files"] += 1
        with open(path, "rb") as fh:
            msg = message_from_binary_file(fh, policy=policy.default)
        sender = clean_email(parseaddr(str(msg["From"] or ""))[1])
        if not sender:
            stats["eml_without_sender"] += 1
            continue
        try:
            sent = parsedate_to_datetime(str(msg["Date"])).astimezone(BRUSSELS).date()
        except (TypeError, ValueError):
            sent = None
            stats["eml_without_date"] += 1
        body = msg.get_body(preferencelist=("plain", "html"))
        text = f"{msg['Subject'] or ''} {body.get_content() if body else ''}"
        if not UNSUB_WORDS.search(text):
            stats["eml_without_unsubscribe_wording"] += 1
        if sender in out:
            stats["eml_repeated_sender"] += 1
        if sender not in out or (sent and (out[sender] is None or sent < out[sender])):
            out[sender] = sent
    stats["unsubscribed_senders"] = len(out)
    return out


def run(raw_dir, run_id):
    raw = Path(raw_dir)
    log = IssueLog(run_id, Path(LIST_FILE).name)
    stats = Counter()
    contacts = read_list(raw / LIST_FILE, log, stats)
    unsubs = read_unsubscribes(raw / EML_DIR, stats)
    customer_emails = set(Customer.objects.values_list("email", flat=True))

    for email, d in contacts.items():
        obj, created = NewsletterContact.objects.get_or_create(email=email, defaults={"source": "master list"})
        obj.first_name = d["first_name"] or obj.first_name
        obj.added = d["added"] or obj.added
        obj.on_send_list = d["sent"] and obj.consent_status != "unsubscribed"  # an old list never re-subscribes anyone
        obj.is_customer = email in customer_emails
        obj.source = obj.source or "master list"
        obj.save()
        stats["contacts_created" if created else "contacts_updated"] += 1

    for email, when in unsubs.items():
        on_list = email in contacts
        stats["unsubscribers_on_list" if on_list else "unsubscribers_not_on_list"] += 1
        obj, _ = NewsletterContact.objects.get_or_create(email=email, defaults={"source": "unsubscribe reply"})
        obj.consent_status = "unsubscribed"
        obj.unsubscribed_at = when or obj.unsubscribed_at
        obj.is_customer = email in customer_emails
        obj.save()
        if on_list and contacts[email]["sent"]:
            stats["unsubscribers_still_on_send_list"] += 1
            log.add("", "sent?", "", "person who unsubscribed is still marked as receiving the newsletter", "warning")
    stats["issues_written"] = log.flush()
    stats["contacts_total"] = NewsletterContact.objects.count()
    stats["contacts_that_are_customers"] = NewsletterContact.objects.filter(is_customer=True).count()
    return dict(stats)
