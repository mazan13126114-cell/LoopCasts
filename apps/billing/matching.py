"""Matching bank payments to open invoices.

Order of rules (see the brief):
 1. a valid structured reference, or an invoice number, in the message;
 2. otherwise the exact amount plus a similar counterparty name.
A payment equal to the price WITHOUT VAT counts as a match with status "paid_wrong_amount".

Result classes: "matched" (safe to confirm in one click), "uncertain" (a human must look), "unmatched".
"""
import re
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from difflib import SequenceMatcher

from apps.imports.common import norm_key

from .models import Invoice
from .reference import invoice_number_from_reference, parse_reference

INVOICE_NR_RE = re.compile(r"\b(20\d{2}-\d{4}|M\d{2}-\d{2}-\d{3})\b", re.I)
NAME_MATCHED = 0.90   # similarity from which an exact-amount candidate is called "matched"
NAME_UNCERTAIN = 0.60  # below this the name says nothing
SLACK_DAYS = 3  # a payment may arrive a few days before the invoice date is booked


@dataclass
class Suggestion:
    status: str  # matched | uncertain | unmatched
    method: str = ""  # reference | amount_name | ""
    invoice: Invoice | None = None
    reason: str = ""
    wrong_amount: bool = False
    alternatives: list = field(default_factory=list)


def name_similarity(a, b) -> float:
    a, b = norm_key(a), norm_key(b)
    if not a or not b:
        return 0.0
    ratio = SequenceMatcher(None, a, b).ratio()
    ta, tb = set(a.split()), set(b.split())
    if min(len(ta), len(tb)) >= 2 and (ta <= tb or tb <= ta):  # "Jan Peeters" vs "Peeters Jan BV": same words, other order/extra
        return max(ratio, 0.95)
    return ratio


class OpenInvoiceIndex:
    """Open invoices indexed once, so matching 1450 payments does not run 1450 queries."""

    def __init__(self, invoices=None):
        invoices = list(Invoice.objects.filter(status="open") if invoices is None else invoices)
        self.by_number = {}
        self.by_amount = {}
        for inv in invoices:
            self.by_number.setdefault(inv.number.upper(), []).append(inv)
            self.by_amount.setdefault(inv.total, []).append(inv)
            if inv.amount_excl != inv.total:
                self.by_amount.setdefault(inv.amount_excl, []).append(inv)


def amount_check(invoice, amount):
    """Return (ok, wrong_amount). ok=False means the amount fits neither total nor price excl. VAT."""
    if amount == invoice.total:
        return True, False
    if amount == invoice.amount_excl:
        return True, True
    return False, False


def suggest(amount, message, name, index: OpenInvoiceIndex, booking_date=None) -> Suggestion:
    amount = Decimal(amount)
    # Rule 1: structured reference or invoice number
    candidates = []
    digits = parse_reference(message)
    if digits:
        nr = invoice_number_from_reference(digits)
        if nr:
            candidates.append(nr.upper())
    candidates += [m.upper() for m in INVOICE_NR_RE.findall(message or "")]
    seen = []
    for nr in candidates:
        if nr not in seen:
            seen.append(nr)
    hits = [inv for nr in seen for inv in index.by_number.get(nr, [])]
    if len(hits) == 1:
        inv = hits[0]
        ok, wrong = amount_check(inv, amount)
        if ok:
            return Suggestion("matched", "reference", inv, "invoice number/reference found, amount fits" + (" (price without VAT)" if wrong else ""), wrong)
        return Suggestion("uncertain", "reference", inv, f"invoice found, but amount {amount} is not {inv.total}")
    if len(hits) > 1:
        return Suggestion("uncertain", "reference", None, "several open invoices have this number", alternatives=hits)
    if seen:
        return Suggestion("unmatched", "", None, "invoice number in message, but no open invoice has it (already paid or unknown)")

    # Rule 2: exact amount plus similar name
    candidates_by_amount = [
        inv for inv in index.by_amount.get(amount, [])
        if booking_date is None or booking_date >= inv.issue_date - timedelta(days=SLACK_DAYS)  # cannot pay an invoice not yet issued
    ]
    scored = sorted(((name_similarity(name, inv.customer_name_snapshot), inv) for inv in candidates_by_amount), key=lambda t: -t[0])
    scored = [(s, inv) for s, inv in scored if s >= NAME_UNCERTAIN]
    if scored:
        best_score, best = scored[0]
        unique = len(scored) == 1 or scored[0][0] - scored[1][0] >= 0.1
        wrong = amount != best.total
        status = "matched" if best_score >= NAME_MATCHED and unique else "uncertain"
        return Suggestion(status, "amount_name", best, f"exact amount, name similarity {best_score:.0%}" + ("" if unique else ", other candidates too"),
                          wrong, alternatives=[inv for _, inv in scored[1:4]])
    return Suggestion("unmatched", "", None, "no invoice number and no open invoice with this amount and a similar name")


def resolve_conflicts(pairs):
    """One open invoice can be paid once: when several payments are suggested for the same invoice, only the best keeps it.

    `pairs` is a list of (payment, Suggestion). Best = a reference match first, then the payment closest after the invoice date.
    The others become "unmatched" with an explanation (they are probably payments of earlier months or other invoices).
    """
    by_invoice = {}
    for i, (payment, s) in enumerate(pairs):
        if s.invoice is not None and s.method:
            by_invoice.setdefault(s.invoice.pk, []).append(i)
    out = list(pairs)
    for idxs in by_invoice.values():
        if len(idxs) < 2:
            continue
        def rank(i):
            payment, s = pairs[i]
            gap = abs((payment.booking_date - s.invoice.issue_date).days)
            return (0 if s.method == "reference" else 1, gap, payment.pk or 0)
        best = min(idxs, key=rank)
        for i in idxs:
            if i != best:
                payment, s = pairs[i]
                out[i] = (payment, Suggestion("unmatched", "", None, f"invoice {s.invoice.number} is already suggested for another payment"))
    return out
