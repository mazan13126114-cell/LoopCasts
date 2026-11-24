"""Import of the KBC bank export (3c). Only incoming payments become Payment rows; the balance column is never stored."""
import csv
import hashlib
import re
from collections import Counter
from pathlib import Path

from apps.billing.models import Payment
from apps.billing.reference import parse_reference

from ..columns import pick, resolve_columns
from ..common import IssueLog, parse_date, parse_decimal

SOURCE = "ADMIN (new)/bank/KBC export 2026-01-01 to 2026-06-30.csv"
INVOICE_NR_RE = re.compile(r"\b(?:20\d{2}-\d{4}|M\d{2}-\d{2}-\d{3})\b", re.I)


BANK_COLUMNS = ["account", "date", "amount", "currency", "counterparty_name", "counterparty_account", "message", "balance"]


def iter_bank_rows(fh, source="bank export"):
    """Yield (line_number, 8 columns in the fixed order of BANK_COLUMNS) from an open text file with the KBC export.

    The columns are found by header name (Dutch KBC names or the aliases in apps/imports/columns.py); missing optional ones become ''.
    Raises MissingColumnsError (a CommandError) when the date or amount column is missing.
    """
    reader = csv.reader(fh, delimiter=";")
    header = [h.strip().lstrip("﻿") for h in (next(reader, None) or [])]
    cols = resolve_columns("bank", header, source)
    for i, row in enumerate(reader, start=2):
        if any(c.strip() for c in row):
            yield i, [str(pick(row, cols[c]) or "") for c in BANK_COLUMNS]


def read_lines(path):
    with open(path, encoding="utf-8-sig", newline="") as fh:
        yield from iter_bank_rows(fh, Path(path).name)


def content_hash(row, occurrence=0):
    """Hash of the content (no balance) plus how many identical lines came before, so the import is idempotent."""
    key = "|".join([row[0], row[1], row[2], row[4], row[5], row[6]]) + f"#{occurrence}"
    return hashlib.sha256(key.encode()).hexdigest()


def run(raw_dir, run_id):
    path = Path(raw_dir) / SOURCE
    log = IssueLog(run_id, path.name)
    stats = Counter()
    seen_hashes = Counter()
    for rownum, row in read_lines(path):
        stats["lines"] += 1
        amount = parse_decimal(row[2])
        booking = parse_date(row[1])
        if amount is None or booking is None:
            stats["skipped_unparseable"] += 1
            log.add(rownum, "date/amount", f"{row[1]} | {row[2]}", "date or amount not understood; line skipped", "error")
            continue
        if amount <= 0:
            stats["outgoing_skipped"] += 1
            continue
        if row[3].strip().upper() != "EUR":
            stats["non_eur"] += 1
            log.add(rownum, "currency", row[3], "currency is not EUR", "warning")
        message = row[6].strip()
        stats["incoming"] += 1
        if not message:
            stats["empty_message"] += 1
        if re.search(r"\b20\d{2}-\d{4}\b", message):
            stats["message_with_invoice_number"] += 1
        if re.search(r"\bM\d{2}-\d{2}-\d{3}\b", message, re.I):
            stats["message_with_monthly_invoice_number"] += 1
        if parse_reference(message):
            stats["message_with_structured_reference"] += 1
        base = content_hash(row)
        occurrence = seen_hashes[base]
        seen_hashes[base] += 1
        _, created = Payment.objects.update_or_create(
            line_hash=content_hash(row, occurrence),
            defaults=dict(
                booking_date=booking, amount=amount, counterparty_name=row[4].strip()[:200],
                counterparty_account=row[5].replace(" ", "")[:64], message=message, imported_from=path.name,
            ),
        )
        stats["created" if created else "updated"] += 1
    stats["issues_written"] = log.flush()
    stats["payments_total"] = Payment.objects.count()
    return dict(stats)
