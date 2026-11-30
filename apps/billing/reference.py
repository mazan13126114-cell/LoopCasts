"""Belgian structured communication (gestructureerde mededeling): +++000/0000/00097+++"""
import re


def check_digits(base: int) -> int:
    """Remainder of the 10-digit base modulo 97; 97 when the remainder is 0."""
    remainder = base % 97
    return remainder or 97


def make_reference(base: int) -> str:
    """Build the reference for a number of at most 10 digits."""
    if not 0 <= base < 10**10:
        raise ValueError("base must have at most 10 digits")
    digits = f"{base:010d}{check_digits(base):02d}"
    return f"+++{digits[:3]}/{digits[3:7]}/{digits[7:]}+++"


_REF_RE = re.compile(r"\+{0,3}\s*(\d{3})\s*/?\s*(\d{4})\s*/?\s*(\d{5})\s*\+{0,3}")


def parse_reference(text):
    """Find a valid structured reference in free text. Returns the 12 digits as str, or None."""
    for m in _REF_RE.finditer(text or ""):
        digits = "".join(m.groups())
        if check_digits(int(digits[:10])) == int(digits[10:]):
            return digits
    return None


def is_valid_reference(text) -> bool:
    return parse_reference(text) is not None


def reference_for_invoice(invoice_number: str) -> str:
    """Reference derived from an invoice number such as '2026-0029' -> base 20260029."""
    year, seq = invoice_number.split("-")
    return make_reference(int(year) * 10000 + int(seq))


def reference_or_blank(invoice_number: str) -> str:
    """Reference for a yearly number (2026-0029); '' for numbers without one, such as monthly M26-01-001."""
    try:
        return reference_for_invoice(invoice_number)
    except ValueError:
        return ""


def invoice_number_from_reference(digits: str):
    """Reverse of reference_for_invoice. Returns '2026-0029' or None."""
    base = int(digits[:10])
    year, seq = divmod(base, 10000)
    if 2000 <= year <= 2999 and seq > 0:
        return f"{year}-{seq:04d}"
    return None
