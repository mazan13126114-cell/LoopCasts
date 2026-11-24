"""Shared helpers for the import commands: parsers, issue logging, dry-run handling.

Rules: never modify raw files, never guess silently (unknown -> ImportIssue), counts only on the console.
"""
import re
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from .models import ImportIssue, ImportRun, MappingRule

from .textutil import norm_key, strip_accents  # noqa: E402,F401  (re-exported for the importers)


def is_month_first(value) -> bool:
    """True when a day/month/year text can only be read month-first (month > 12)."""
    m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})", str(value or "").strip())
    return bool(m and int(m[2]) > 12 and int(m[1]) <= 12)


def is_ambiguous_date(value) -> bool:
    """True for a day/month/year TEXT where both numbers are 12 or less and different (05/01/2026 could be 5 Jan or 1 May).
    We read these day-first, as agreed; the report counts them so a human knows how many dates rest on that rule."""
    m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})", str(value or "").strip()) if isinstance(value, str) else None
    return bool(m and int(m[1]) <= 12 and int(m[2]) <= 12 and m[1] != m[2])


def count_date_reading(counter, value):
    """Add to `counter` how this raw date text was read: 'ambiguous_dates' (day-first by rule) and 'dates_swapped' (month-first)."""
    if is_ambiguous_date(value):
        counter["ambiguous_dates"] += 1
    if is_month_first(value):
        counter["dates_swapped"] += 1


def clean_email(value):
    """Trim, lowercase and repair two safe typos ('@@' and a comma in the domain).
    Returns '' when the value is still not a plausible address."""
    email = str(value or "").strip().lower().replace(" ", "")
    email = re.sub(r"^mailto:", "", email).strip("<>;,.:")
    email = email.replace("@@", "@")
    if "@" in email:
        local, _, domain = email.partition("@")
        email = local + "@" + domain.replace(",", ".")
    if not email:
        return ""
    try:
        validate_email(email)
    except ValidationError:
        return ""
    return email


def clean_vat_number(value) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", str(value or "")).upper()


# ---------------------------------------------------------------- dates

# ---------------------------------------------------------------- editable rules (MappingRule table)

_cache = None  # {field: {raw_value: target_value}} while a run is active


class rule_cache:
    """`with rule_cache():` loads all MappingRules once for the whole import run (no query per cell).
    A rule saved by staff therefore applies from the NEXT run, without a deploy."""

    def __enter__(self):
        global _cache
        _cache = {}
        for field, raw, target in MappingRule.objects.values_list("field", "raw_value", "target_value"):
            _cache.setdefault(field, {})[raw] = target
        return self

    def __exit__(self, *exc):
        global _cache
        _cache = None


def lookup(field, raw):
    """Target value of the rule for this raw spelling, or None. Outside a run it asks the database directly."""
    key = norm_key(raw)
    if not key:
        return None
    if _cache is not None:
        return _cache.get(field, {}).get(key)
    return MappingRule.objects.filter(field=field, raw_value=key).values_list("target_value", flat=True).first()


def _make_date(y, m, d):
    try:
        return date(int(y), int(m), int(d))
    except (ValueError, TypeError):
        return None


def parse_date(value, default_year=None):
    """Parse dates from the old files. Day comes first unless the value is ISO (yyyy-mm-dd).

    Accepts real dates, 05/01/2026, 5-1-26, 2026-01-05, 05.01.2026 and '5 nov' (year = default_year).
    Returns a date, or None when it cannot be parsed.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?", s)
    if m:
        return _make_date(m[1], m[2], m[3])
    m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})", s)
    if m:
        y = int(m[3])
        if y < 100:
            y += 2000
        if int(m[2]) > 12 and int(m[1]) <= 12:  # impossible day-first, so it was typed month-first
            return _make_date(y, m[1], m[2])
        return _make_date(y, m[2], m[1])
    m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?(?:\s+(\d{2}|\d{4}))?", s)
    month = lookup("month", m[2]) if m else None
    if month and month.isdigit():
        y = int(m[3]) if m[3] else default_year
        if y is None:
            return None
        if y < 100:
            y += 2000
        return _make_date(y, month, m[1])
    return None


# ---------------------------------------------------------------- money


def parse_decimal(value):
    """'180,29', 'EUR 149', '149.00', 149 -> Decimal. Returns None if impossible."""
    if value is None or value == "":
        return None
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, float):
        return Decimal(str(value))
    s = re.sub(r"[€\s ]|EUR", "", str(value), flags=re.I)
    if not s:
        return None
    if "," in s and "." in s:  # 1.234,56 or 1,234.56: the last separator is the decimal one
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    else:
        s = s.replace(",", ".")
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


# ---------------------------------------------------------------- countries, products, levels, colours (all from MappingRule)


def map_country(value):
    """ISO code for a spelling, or None when no rule knows it (the importer then logs an ImportIssue)."""
    return lookup("country", value)


def map_product(value):
    return lookup("product", value)


def map_level(value):
    return lookup("level", value)


def status_for_fill(fill_key):
    """Invoice status for a fill colour key (ARGB text, or 'none' for no fill); None when unknown."""
    return lookup("fill_colour", fill_key)


# ---------------------------------------------------------------- issues and runs


class IssueLog:
    """Collects ImportIssue rows for one source file. Old unresolved issues of the same file are replaced,
    so running an import twice does not duplicate issues."""

    def __init__(self, run_id, source_file):
        self.run_id = run_id
        self.source_file = source_file
        self.items = []
        ImportIssue.objects.filter(source_file=source_file, resolved=False).delete()

    def add(self, row_ref, field, raw_value, problem, severity="warning"):
        self.items.append(
            ImportIssue(
                run_id=self.run_id, source_file=self.source_file, row_ref=str(row_ref), field=field,
                raw_value=str(raw_value)[:2000], problem=problem[:300], severity=severity,
            )
        )

    def flush(self):
        ImportIssue.objects.bulk_create(self.items)
        n = len(self.items)
        self.items = []
        return n


def new_run_id():
    return timezone.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def finish_run(command, run_id, stats, dry_run):
    """Store statistics for the cleaning report (only for real runs). Rolls back everything on dry-run."""
    if dry_run:
        transaction.set_rollback(True)
    else:
        ImportRun.objects.update_or_create(command=command, defaults={"run_id": run_id, "stats": stats})

