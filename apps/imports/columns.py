"""Column configuration of the imports: find columns by HEADER NAME, never by position.

One list per source file: (canonical name, required?, accepted header names). A header is accepted when, after
normalising (lowercase, no accents, punctuation -> space), it equals the canonical name or one of its aliases.
To accept a new header spelling, add it to the alias list below (one line, no other code changes).
A missing REQUIRED column stops the import with a clear message; a missing optional column just leaves that field empty.
"""
import re

from django.core.management.base import CommandError

from .textutil import norm_key

COLUMNS = {
    "orders": [
        ("date", True, ["date", "order date", "datum", "besteldatum"]),
        ("name", False, ["name", "customer", "customer name", "naam", "klant"]),
        ("email", True, ["email", "mail", "email address", "emailadres"]),
        ("company", False, ["company", "company name", "bedrijf", "bedrijfsnaam"]),
        ("vat_number", False, ["vat number", "vat", "vat no", "vat nr", "btw nummer", "btw nr", "btw-nummer", "btw"]),
        ("country", True, ["country", "land", "country code", "countrycode"]),
        ("product", True, ["product", "product name", "item", "article", "artikel"]),
        ("price_excl", True, ["price excl", "price excl vat", "price", "amount excl", "amount excl vat", "prijs", "prijs excl btw", "prijs excl"]),
        ("invoice_nr", False, ["invoice nr", "invoice number", "invoice no", "invoice", "factuurnummer", "factuur nr", "factuurnr"]),
        ("remark", False, ["remark", "remarks", "notes", "note", "comment", "comments", "opmerking", "opmerkingen"]),
    ],
    "invoices_2026": [
        ("invoice_nr", True, ["invoice nr", "invoice number", "invoice no", "invoice", "factuurnummer", "factuur nr", "factuurnr"]),
        ("date", True, ["date", "invoice date", "datum", "factuurdatum"]),
        ("customer", False, ["customer", "customer name", "name", "klant", "naam"]),
        ("amount_excl", True, ["amount excl", "amount excl vat", "excl", "excl vat", "net", "bedrag excl", "bedrag excl btw"]),
        ("vat", True, ["vat", "vat amount", "btw", "btw bedrag"]),
        ("total", True, ["total", "total incl", "total incl vat", "gross", "totaal", "totaal incl btw"]),
        ("remark", False, ["remark", "remarks", "notes", "comment", "opmerking", "opmerkingen"]),
    ],
    "invoices_monthly": [
        ("invoice_nr", True, ["invoice nr", "invoice number", "invoice no", "invoice", "factuurnummer", "factuur nr", "factuurnr"]),
        ("date", True, ["date", "invoice date", "datum", "factuurdatum"]),
        ("customer", False, ["customer", "customer name", "name", "klant", "naam"]),
        ("email", True, ["email", "mail", "email address", "emailadres"]),
        ("amount_excl", True, ["amount excl", "amount excl vat", "excl", "excl vat", "net", "bedrag excl", "bedrag excl btw"]),
        ("vat", True, ["vat", "vat amount", "btw", "btw bedrag"]),
        ("total", True, ["total", "total incl", "total incl vat", "gross", "totaal", "totaal incl btw"]),
    ],
    "bank": [
        ("account", False, ["rekeningnummer", "account", "account number", "iban", "own account"]),
        ("date", True, ["datum", "date", "booking date", "boekingsdatum", "boekdatum"]),
        ("amount", True, ["bedrag", "amount", "value", "bedrag eur"]),
        ("currency", False, ["munt", "currency", "valuta"]),
        ("counterparty_name", False, ["naam tegenpartij", "counterparty name", "counterparty", "name", "tegenpartij"]),
        ("counterparty_account", False, ["rekening tegenpartij", "counterparty account", "counterparty iban", "iban tegenpartij"]),
        ("message", False, ["vrije mededeling", "message", "communication", "free message", "mededeling", "omschrijving"]),
        ("balance", False, ["saldo", "balance"]),
    ],
    "course_catalogue": [
        ("title", True, ["title", "course", "course title", "titel", "cursus"]),
        ("level", True, ["level", "niveau"]),
        ("videos", False, ["videos", "video count", "number of videos", "aantal videos", "video s"]),
        ("total_duration", True, ["total duration", "duration", "total length", "totale duur", "duur"]),
        ("status", True, ["status"]),
        ("published", False, ["published", "publish date", "published on", "gepubliceerd"]),
        ("single_price", False, ["single price", "price", "single course price", "prijs", "enkele prijs"]),
    ],
    "vimeo": [
        ("video_id", True, ["video id", "id", "vimeo id", "videoid"]),
        ("title", True, ["title", "video title", "name", "titel"]),
        ("folder", True, ["folder", "project", "folder name", "map"]),
        ("duration_seconds", False, ["duration seconds", "duration", "duration s", "length seconds"]),
        ("privacy", True, ["privacy", "privacy view", "view privacy"]),
        ("embed_domains", False, ["embed domains", "embed domain", "domains"]),
        ("has_description", False, ["has description", "description", "has desc"]),
        ("has_chapters", False, ["has chapters", "chapters"]),
        ("has_captions", False, ["has captions", "captions", "has subtitles", "subtitles"]),
        ("uploaded", False, ["uploaded", "upload date", "created", "uploaded on"]),
    ],
    "newsletter": [
        ("email", True, ["email", "mail", "email address", "emailadres"]),
        ("first_name", False, ["first name", "firstname", "voornaam", "name"]),
        ("added", False, ["added", "date added", "added on", "toegevoegd"]),
        ("sent", False, ["sent", "sent?", "verzonden", "mailed"]),
    ],
}


class MissingColumnsError(CommandError):
    """A required column was not found in the header row. The message names the column and the accepted headers."""


def norm_header(value) -> str:
    """Comparable form of a header: lowercase, no accents, no punctuation and no spaces ('E-mail' == 'e mail' == 'email')."""
    return re.sub(r"[^a-z0-9]+", "", norm_key(value))


def resolve_columns(spec_name, header, source):
    """Map canonical column name -> index in `header` (None when an optional column is absent).

    `header` is the list of header cells of the sheet/file; `source` is shown in error messages, e.g. "orders 2026.xlsx, sheet 'orders'".
    """
    found = {}
    normed = [norm_header(h) for h in (header or [])]
    for canonical, _required, aliases in COLUMNS[spec_name]:
        accepted = {norm_header(canonical)} | {norm_header(a) for a in aliases}
        found[canonical] = next((i for i, h in enumerate(normed) if h and h in accepted), None)
    missing = [(c, a) for c, req, a in COLUMNS[spec_name] if req and found[c] is None]
    if missing:
        seen = ", ".join(repr(str(h)) for h in (header or []) if h not in (None, "")) or "(empty header row)"
        lines = [f"- required column '{c}' not found; accepted headers: {', '.join(dict.fromkeys([c] + a))}" for c, a in missing]
        raise MissingColumnsError(
            f"Cannot import {source}: {len(missing)} required column(s) missing.\n" + "\n".join(lines)
            + f"\nHeaders found: {seen}\nFix the header in the file, or add the new spelling to apps/imports/columns.py."
        )
    return found


def pick(values, index):
    """Value at `index` of a row, or None when the column is absent or the row is short."""
    return values[index] if index is not None and index < len(values) else None
