"""Shared helpers for the import commands: parsers, issue logging, dry-run handling.

Rules: never modify raw files, never guess silently (unknown -> ImportIssue), counts only on the console.
"""
import re
import unicodedata
import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from .models import ImportIssue, ImportRun

# ---------------------------------------------------------------- text helpers


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def norm_key(s) -> str:
    return re.sub(r"\s+", " ", strip_accents(str(s or "")).casefold()).strip()


def is_month_first(value) -> bool:
    """True when a day/month/year text can only be read month-first (month > 12)."""
    m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})", str(value or "").strip())
    return bool(m and int(m[2]) > 12 and int(m[1]) <= 12)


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

MONTHS = {
    "jan": 1, "feb": 2, "mrt": 3, "mar": 3, "apr": 4, "mei": 5, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "dec": 12,
}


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
    if m and m[2].lower() in MONTHS:
        y = int(m[3]) if m[3] else default_year
        if y is None:
            return None
        if y < 100:
            y += 2000
        return _make_date(y, MONTHS[m[2].lower()], m[1])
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


# ---------------------------------------------------------------- countries

_COUNTRY_NAMES = {
    "BE": ["be", "b", "belgium", "belgie", "belgique", "belgien"],
    "NL": ["nl", "netherlands", "the netherlands", "nederland", "holland"],
    "FR": ["fr", "france", "frankrijk"],
    "DE": ["de", "germany", "deutschland", "duitsland"],
    "IT": ["it", "italy", "italia", "italie"],
    "ES": ["es", "spain", "espana", "spanje"],
    "LU": ["lu", "luxembourg", "luxemburg"],
    "IE": ["ie", "ireland", "ierland"],
    "PL": ["pl", "poland", "polen", "polska"],
    "GB": ["gb", "uk", "united kingdom", "great britain"],
    "US": ["us", "usa", "united states", "united states of america"],
    "CH": ["ch", "switzerland", "zwitserland", "schweiz"],
}
COUNTRY_MAP = {name: code for code, names in _COUNTRY_NAMES.items() for name in names}

def map_country(value):
    """Return ISO code or None for unknown values."""
    return COUNTRY_MAP.get(norm_key(value))


# ---------------------------------------------------------------- products

PRODUCT_MAP = {
    "yearly subscription": "yearly",
    "monthly subscription": "monthly",
    "team licence": "team",
    "team license": "team",
    "single course": "single",
    "yearly": "yearly", "monthly": "monthly", "team": "team", "single": "single",
}


def map_product(value):
    return PRODUCT_MAP.get(norm_key(value))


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

