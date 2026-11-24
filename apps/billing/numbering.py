"""Invoice numbers: consecutive per year, no gaps, no duplicates."""
import re
import time

from django.db import OperationalError, models, transaction

from .models import Invoice, InvoiceCounter

NUMBER_RE = re.compile(r"^(\d{4})-(\d{4})$")


def format_number(year: int, seq: int) -> str:
    return f"{year}-{seq:04d}"


def _highest_existing(year: int) -> int:
    best = 0
    for n in Invoice.objects.filter(number__startswith=f"{year}-").values_list("number", flat=True):
        m = NUMBER_RE.match(n)
        if m:
            best = max(best, int(m.group(2)))
    return best


def next_invoice_number(year: int) -> str:
    """Hand out the next number for `year`.

    The counter row is locked with SELECT ... FOR UPDATE inside a transaction, so two
    simultaneous requests wait for each other instead of reading the same value.
    Call it inside the same transaction that saves the invoice, so a failed save
    does not burn a number.
    """
    with transaction.atomic():
        InvoiceCounter.objects.get_or_create(year=year, defaults={"last_number": _highest_existing(year)})
        # A write first: takes the row lock on every backend (SQLite has no FOR UPDATE).
        InvoiceCounter.objects.filter(year=year).update(last_number=models.F("last_number") + 1)
        counter = InvoiceCounter.objects.select_for_update().get(year=year)
        return format_number(year, counter.last_number)


def next_invoice_number_retry(year: int, attempts: int = 20) -> str:
    """Same, but retries when SQLite reports 'database is locked' (not needed on Postgres)."""
    for i in range(attempts):
        try:
            return next_invoice_number(year)
        except OperationalError:
            time.sleep(0.05 * (i + 1))
    raise OperationalError("could not obtain an invoice number")


def find_gaps_and_duplicates(numbers, year=None):
    """Return (gaps, duplicates) for invoice numbers like '2026-0029'. Pure function."""
    seen, dups, seqs = set(), set(), {}
    for n in numbers:
        m = NUMBER_RE.match(n or "")
        if not m:
            continue
        if n in seen:
            dups.add(n)
        seen.add(n)
        seqs.setdefault(int(m.group(1)), set()).add(int(m.group(2)))
    gaps = []
    for y, s in seqs.items():
        if year and y != year:
            continue
        gaps += [format_number(y, i) for i in range(1, max(s)) if i not in s]
    return sorted(gaps), sorted(dups)
