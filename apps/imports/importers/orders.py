"""Import of the order spreadsheets (3a)."""
import difflib
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

import openpyxl

from apps.billing.vat import calculate_vat
from apps.courses.models import Course
from apps.customers.models import Customer
from apps.orders.models import Discount, Order, Product
from apps.orders.services import find_discount_in_text

from ..columns import pick, resolve_columns
from ..common import (
    IssueLog, clean_email, count_date_reading, clean_vat_number, is_month_first, map_country, map_product, norm_key, parse_date, parse_decimal,
)

SOURCES = [("ADMIN/orders 2025.xlsx", 2025), ("ADMIN (new)/orders 2026.xlsx", 2026)]
CONFLICT_COPY = "ADMIN (new)/orders 2026 (Lotte's conflicted copy 2026-03-12).xlsx"
INVOICE_RE = re.compile(r"^\d{4}-\d{4}$")
_PCT_IN_REMARK = re.compile(r"-\s*(\d+(?:\.\d+)?)\s*%")


def pct_from_remark(text):
    """Extract a percentage like '-30%' from a remark string, or None."""
    m = _PCT_IN_REMARK.search(str(text or ""))
    return Decimal(m.group(1)) if m else None


ORDER_COLUMNS = ["date", "name", "email", "company", "vat_number", "country", "product", "price_excl", "invoice_nr", "remark"]


def read_rows(path):
    """Yield (excel_row_number, [10 values]) for non-empty rows of sheet 'orders'.

    Columns are found by header name (see apps/imports/columns.py); the values come out in the fixed order of ORDER_COLUMNS.
    """
    path = Path(path)
    ws = openpyxl.load_workbook(path, data_only=True, read_only=True)["orders"]
    rows = ws.iter_rows(values_only=True)
    cols = resolve_columns("orders", list(next(rows, ())), f"{path.name}, sheet 'orders'")
    for i, row in enumerate(rows, start=2):
        values = [pick(row, cols[c]) for c in ORDER_COLUMNS]
        if any(v not in (None, "") for v in values):
            yield i, values


class CourseMatcher:
    """Match the free text after 'course:' to a catalogue title, without silent guesses.

    Order of rules: exact; the title is at the start of the text (noise follows); the text is the start of exactly one title or a
    phrase inside exactly one title; fuzzy match with ratio >= 0.8. Several candidates -> ambiguous -> no match.
    `last_method` tells how the last match was made ('exact', 'title_prefix', 'unique_partial', 'fuzzy', 'ambiguous', 'none').
    """

    def __init__(self):
        self.titles = {norm_key(c.title): c for c in Course.objects.all()}
        self.last_method = "none"

    def _result(self, method, course=None):
        self.last_method = method
        return course

    def match(self, text):
        key = norm_key(text)
        if not key or not self.titles:
            return self._result("none")
        if key in self.titles:
            return self._result("exact", self.titles[key])
        starts = [t for t in self.titles if key.startswith(t + " ")]
        if starts:
            best = max(starts, key=len)
            return self._result("title_prefix", self.titles[best])
        words = key.split()
        for n in range(len(words), 0, -1):  # longest leading words first, so trailing noise is dropped
            phrase = " ".join(words[:n])
            hits = [t for t in self.titles if t.startswith(phrase + " ") or f" {phrase} " in f" {t} " or t.endswith(" " + phrase)]
            if len(hits) == 1:
                return self._result("unique_partial", self.titles[hits[0]])
            if len(hits) > 1:
                return self._result("ambiguous")
        close = difflib.get_close_matches(key, list(self.titles), n=1, cutoff=0.8)
        if close:
            return self._result("fuzzy", self.titles[close[0]])
        return self._result("none")


def clean_row(values, default_year):
    """Turn raw spreadsheet values into a dict plus a list of (field, raw, problem, severity) problems."""
    date_, name, email, company, vat, country, product, price, inv, remark = values
    problems = []
    d = parse_date(date_, default_year)
    if d is None:
        problems.append(("date", date_, "date not understood; row skipped", "error"))
    if d is not None and is_month_first(date_):
        problems.append(("date", date_, "month-first date swapped to day-first", "info"))
    e = clean_email(email)
    if e and e != str(email).strip().lower():
        problems.append(("email", "", "email typo repaired (double at-sign, comma in domain or inner spaces)", "info"))
    if not e:
        problems.append(("email", email, "email missing or invalid; row skipped", "error"))
    c = map_country(country)
    if c is None:
        problems.append(("country", country, "unknown country; VAT could not be decided properly", "error"))
    p = map_product(product)
    if p is None:
        problems.append(("product", product, "unknown product; row skipped", "error"))
    pr = parse_decimal(price)
    if pr is None:
        problems.append(("price_excl", price, "price not understood; row skipped", "error"))
    inv_text = str(inv).strip() if inv not in (None, "") else ""
    invoice_nr = inv_text if INVOICE_RE.match(inv_text) else ""
    if inv_text and not invoice_nr and inv_text.lower() != "waiting":
        problems.append(("invoice_nr", inv_text, "invoice number has an unexpected format", "warning"))
    company_s = str(company or "").strip()
    vat_s = clean_vat_number(vat)
    if company_s and not vat_s:
        problems.append(("vat_number", "", "company without VAT number (order kept)", "warning"))
    return {
        "date": d, "email": e, "country": c or "", "product": p, "price": pr,
        "invoice_nr": invoice_nr, "no_invoice": not invoice_nr,
        "name": str(name or "").strip(), "company": company_s, "vat": vat_s,
        "remark": str(remark or "").strip(),
    }, problems


FATAL_FIELDS = {"date", "email", "product", "price_excl"}


def import_file(rel_path, year, raw_dir, run_id, matcher, stats):
    path = Path(raw_dir) / rel_path
    log = IssueLog(run_id, Path(rel_path).name)
    products = {p.code: p for p in Product.objects.all()}
    discounts = list(Discount.objects.all())
    problem_counts = stats.setdefault("problems", Counter())
    seen = {"rows": 0, "created": 0, "updated": 0, "skipped": 0, "no_invoice_number": 0}
    for rownum, values in read_rows(path):
        seen["rows"] += 1
        row, problems = clean_row(values, year)
        date_counts = Counter()
        count_date_reading(date_counts, values[0])
        for k, n in date_counts.items():
            seen[k] = seen.get(k, 0) + n
        fatal = False
        for field, raw, text, sev in problems:
            log.add(rownum, field, raw, text, sev)
            problem_counts[f"{field}: {text}"] += 1
            fatal = fatal or (field in FATAL_FIELDS and sev == "error")
        if fatal:
            seen["skipped"] += 1
            continue
        if row["no_invoice"]:
            seen["no_invoice_number"] += 1
            kind = "invoice_cell_says_waiting" if str(values[8] or "").strip().lower() == "waiting" else "invoice_cell_blank"
            seen[kind] = seen.get(kind, 0) + 1

        customer, _ = Customer.objects.get_or_create(email=row["email"])
        changed = False
        for attr, val in (("name", row["name"]), ("company", row["company"]), ("vat_number", row["vat"]), ("country", row["country"])):
            if val and not getattr(customer, attr):
                setattr(customer, attr, val)
                changed = True
        if changed:
            customer.save()

        product = products[row["product"]]
        if row["price"] != product.price_excl:
            problem_counts["price differs from list price (info)"] += 1
            log.add(rownum, "price_excl", row["price"], f"price differs from list price {product.price_excl}", "info")

        course = None
        if row["product"] == "single":
            m = re.match(r"\s*course\s*:\s*(.+)", row["remark"], re.I)
            course = matcher.match(m.group(1)) if m else None
            if m:
                problem_counts[f"course match: {matcher.last_method} (info)"] += 1
            if course is None:
                text = {"ambiguous": "single course: several catalogue titles fit; not linked"}.get(
                    matcher.last_method, "single course: course not found in catalogue") if m else "single course without 'course:' remark"
                log.add(rownum, "remark", row["remark"], text, "warning")
                problem_counts[text] += 1

        vat = calculate_vat(row["price"], row["country"], row["vat"], is_company=bool(row["company"]))
        discount_code_found = find_discount_in_text(row["remark"], discounts)
        disc_obj = next((d for d in discounts if d.code == discount_code_found), None)
        # The spreadsheet stores the LIST price even for discounted orders.
        # We record what the remark claims; the actual saving is verified against the invoice register later.
        if discount_code_found:
            disc_pct_claimed = disc_obj.percentage if disc_obj else pct_from_remark(row["remark"])
            seen["with_discount"] = seen.get("with_discount", 0) + 1
            if discount_code_found == "STUDENT":
                seen["student_discount_mentioned"] = seen.get("student_discount_mentioned", 0) + 1
        else:
            disc_pct_claimed = None
        _, created = Order.objects.update_or_create(
            legacy_reference=f"orders{year}:{rownum}",
            defaults=dict(
                customer=customer, product=product, course=course, order_date=row["date"], country=row["country"],
                price_excl=vat.price_excl,
                discount_code="", discount_percentage=Decimal("0.00"), discount_amount=None,
                discount_code_claimed=discount_code_found,
                discount_percentage_claimed=disc_pct_claimed,
                discount_status="claimed_unverified" if discount_code_found else "none",
                vat_rate=vat.vat_rate, vat_amount=vat.vat_amount,
                total=vat.total, reverse_charge=vat.reverse_charge, source="import", remark=row["remark"],
                invoice_nr=row["invoice_nr"], status="invoiced" if row["invoice_nr"] else "pending",
            ),
        )
        seen["created" if created else "updated"] += 1
    seen["issues_written"] = log.flush()
    stats["files"][Path(rel_path).name] = seen


def conflict_copy_diff(raw_dir):
    """Counts-only comparison of Lotte's conflicted copy with the real orders 2026 file."""
    def fingerprints(rel):
        out = Counter()
        for _, v in read_rows(Path(raw_dir) / rel):
            out[(
                str(parse_date(v[0], 2026)), clean_email(v[2]), map_product(v[6]), str(parse_decimal(v[7])),
                str(v[8] or "").strip(), map_country(v[5]),
            )] += 1
        return out

    main, copy = fingerprints(SOURCES[1][0]), fingerprints(CONFLICT_COPY)
    only_main, only_copy = main - copy, copy - main
    keys_main = {(k[1], k[2]) for k in only_main}
    return {
        "rows_in_main": sum(main.values()),
        "rows_in_copy": sum(copy.values()),
        "identical_rows": sum((main & copy).values()),
        "only_in_main": sum(only_main.values()),
        "only_in_copy": sum(only_copy.values()),
        "only_in_copy_but_same_person_and_product_in_main": sum(1 for k in only_copy.elements() if (k[1], k[2]) in keys_main),
    }


def run(raw_dir, run_id):
    stats = {"files": {}}
    matcher = CourseMatcher()
    for rel, year in SOURCES:
        import_file(rel, year, raw_dir, run_id, matcher, stats)
    stats["problems"] = dict(stats["problems"])
    stats["orders_with_discount_claimed"] = sum(f.get("with_discount", 0) for f in stats["files"].values())
    stats["student_discount_mentioned"] = sum(f.get("student_discount_mentioned", 0) for f in stats["files"].values())
    stats["orders_price_differs_from_list"] = stats["problems"].get("price differs from list price (info)", 0)
    stats["conflict_copy_not_imported"] = conflict_copy_diff(raw_dir)
    stats["orders_total"] = Order.objects.filter(source="import").count()
    return stats
