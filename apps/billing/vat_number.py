"""Basic format check of EU VAT numbers, plus a placeholder for the real VIES check.

A format check only says "this looks like a VAT number of that country". It does NOT prove the number exists
or belongs to the company. For that the EU VIES service must be asked (see `vies_check`).
"""
import re

# Simplified pattern for the part after the country prefix (Greece uses the prefix EL, not GR).
PATTERNS = {
    "AT": r"U\d{8}", "BE": r"[01]\d{9}", "BG": r"\d{9,10}", "CY": r"\d{8}[A-Z]", "CZ": r"\d{8,10}",
    "DE": r"\d{9}", "DK": r"\d{8}", "EE": r"\d{9}", "ES": r"[A-Z0-9]\d{7}[A-Z0-9]", "FI": r"\d{8}",
    "FR": r"[A-Z0-9]{2}\d{9}", "GR": r"\d{9}", "HR": r"\d{11}", "HU": r"\d{8}", "IE": r"[A-Z0-9]{8,9}",
    "IT": r"\d{11}", "LT": r"(\d{9}|\d{12})", "LU": r"\d{8}", "LV": r"\d{11}", "MT": r"\d{8}",
    "NL": r"\d{9}B\d{2}", "PL": r"\d{10}", "PT": r"\d{9}", "RO": r"\d{2,10}", "SE": r"\d{12}",
    "SI": r"\d{8}", "SK": r"\d{10}",
}
PREFIX = {"GR": "EL"}


def normalize(vat_number) -> str:
    return re.sub(r"[\s.\-]", "", str(vat_number or "")).upper()


def check_vat_format(country, vat_number):
    """Return (ok, message). `country` is the customer's ISO code (must be an EU country)."""
    country = (country or "").upper()
    number = normalize(vat_number)
    if country not in PATTERNS:
        return False, "VAT numbers are only checked for EU countries."
    prefix = PREFIX.get(country, country)
    if not number.startswith(prefix):
        return False, f"A VAT number from this country starts with {prefix}."
    if not re.fullmatch(PATTERNS[country], number[len(prefix):]):
        return False, f"This does not look like a valid {prefix} VAT number."
    return True, ""


def vies_check(vat_number):
    """PLACEHOLDER for the real check with the EU VIES service (https://ec.europa.eu/taxation_customs/vies/).

    NOT IMPLEMENTED on purpose: it needs a network call and the service is often down, so a later version
    should call it in the background and keep the order pending until it answers.
    Returns None (= "unknown, not checked") so callers never treat a number as verified.
    """
    return None
