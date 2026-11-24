"""Tiny text helpers without database access (so models can use them too)."""
import re
import unicodedata


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def norm_key(s) -> str:
    """Lowercase, no accents, single spaces. Used to compare spellings, headers and rule keys."""
    return re.sub(r"\s+", " ", strip_accents(str(s or "")).casefold()).strip()
