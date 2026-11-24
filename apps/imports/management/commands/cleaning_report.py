from collections import Counter, defaultdict

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db.models import Count
from django.utils import timezone

from apps.imports.models import ImportIssue, ImportRun
from apps.orders.models import Order

# (label, command, path in stats, expected from the brief)
EXPECTED = [
    ("Orders 2025 rows", "import_orders", ("files", "orders 2025.xlsx", "rows"), 707),
    ("Orders 2026 rows", "import_orders", ("files", "orders 2026.xlsx", "rows"), 300),
    ("Invoices sheet 2026 rows", "import_invoices", ("sheets", "2026", "rows"), 282),
    ("Invoices sheet 2026 paid (green)", "import_invoices", ("sheets", "2026", "status_paid"), 206),
    ("Invoices sheet 2026 paid, wrong amount (orange)", "import_invoices", ("sheets", "2026", "status_paid_wrong_amount"), 6),
    ("Invoices sheet 2026 open (no fill)", "import_invoices", ("sheets", "2026", "status_open"), 70),
    ("Invoices sheet monthly rows", "import_invoices", ("sheets", "monthly", "rows"), 1272),
    ("Bank lines", "import_bank", ("lines",), 1486),
    ("Bank incoming", "import_bank", ("incoming",), 1450),
    ("Bank incoming with empty message", "import_bank", ("empty_message",), 225),
    ("Bank messages with an invoice number (2026-NNNN)", "import_bank", ("message_with_invoice_number",), 61),
    ("Website users rows", "import_users", ("rows",), 1961),
    ("Active accounts past end date", "import_users", ("active_but_expired",), 123),
    ("Emails used more than once in users table", "import_users", ("emails_appearing_more_than_once",), 20),
    ("Courses", "import_courses", ("courses_total",), 60),
    ("Videos", "import_courses", ("videos_total",), 599),
    ("Vimeo folders", "import_courses", ("vimeo_folders",), 59),
    ("Videos not private (public by mistake)", "import_courses", ("videos_public_by_mistake",), 3),
    ("Videos with captions", "import_courses", ("videos_with_captions",), 0),
    ("Newsletter list rows", "import_newsletter", ("list_rows",), 6195),
    ("Newsletter duplicate rows (brief says about 228)", "import_newsletter", ("list_duplicates_removed",), 228),
    ("Unsubscribe e-mail files", "import_newsletter", ("eml_files",), 46),
    ("Unsubscribers still on the list", "import_newsletter", ("unsubscribers_on_list",), 16),
]


def iter_stats(stats):
    """All (key, number) pairs of a nested statistics dict."""
    for key, value in stats.items():
        if isinstance(value, dict):
            yield from iter_stats(value)
        elif isinstance(value, int):
            yield key, value


def dig(stats, path):
    for key in path:
        if not isinstance(stats, dict) or key not in stats:
            return None
        stats = stats[key]
    return stats


class Command(BaseCommand):
    help = "Write data/reports/cleaning_report.md (counts only, no personal data)."

    def handle(self, *args, **opts):
        runs = {r.command: r for r in ImportRun.objects.all()}
        lines = ["# Cleaning report", "", f"Generated {timezone.localtime():%d/%m/%Y %H:%M}. Counts only: no names, emails or bank lines.", ""]

        lines += ["## Expected counts from the brief versus what was found", "", "| Check | Expected | Found | Result |", "|---|---:|---:|---|"]
        for label, cmd, path, expected in EXPECTED:
            run = runs.get(cmd)
            found = dig(run.stats, path) if run else None
            if found is None:
                result = "not run"
            elif found == expected:
                result = "OK"
            elif "about" in label and abs(found - expected) <= 3:
                result = "OK (about)"
            else:
                result = "DIFFERENT"
            lines.append(f"| {label} | {expected} | {'-' if found is None else found} | {result} |")

        inv = runs.get("import_invoices")
        if inv:
            lines += ["", "## Invoice numbers", "",
                      f"- Duplicate invoice numbers: {', '.join(inv.stats.get('duplicate_invoice_numbers', [])) or 'none'}",
                      f"- Missing invoice numbers (gaps): {', '.join(inv.stats.get('missing_invoice_numbers', [])) or 'none'}"]
            s = inv.stats["sheets"]["2026"]
            lines += [f"- VAT in the register differs from the VAT rules: {s.get('vat_mismatch', 0)}",
                      f"- Amount + VAT is not the total: {s.get('total_not_sum', 0)}",
                      f"- Invoices not linked to an order: {s.get('no_order_found', 0)} without order, {s.get('ambiguous_order', 0)} ambiguous"]

        orders = runs.get("import_orders")
        if orders:
            c = orders.stats.get("conflict_copy_not_imported", {})
            lines += ["", "## Conflicted copy of orders 2026 (not imported)", ""]
            lines += [f"- {k.replace('_', ' ')}: {v}" for k, v in c.items()]
            lines += ["", "## Order problems by type", ""]
            lines += [f"- {k}: {v}" for k, v in sorted(orders.stats.get("problems", {}).items())]
            # Discount breakdown from live Order table (counts only)
            by_code = dict(
                Order.objects.filter(source="import").exclude(discount_code_claimed="")
                .values_list("discount_code_claimed").annotate(n=Count("id")).values_list("discount_code_claimed", "n")
            )
            verified_by_code = dict(
                Order.objects.filter(source="import", discount_status="applied_known").exclude(discount_code_claimed="")
                .values_list("discount_code_claimed").annotate(n=Count("id")).values_list("discount_code_claimed", "n")
            )
            # 2025 orders have no invoice register so their claimed discounts cannot be verified
            unverifiable_2025 = Order.objects.filter(
                source="import", discount_status="claimed_unverified",
                legacy_reference__startswith="orders2025:"
            ).count()
            student_count = orders.stats.get("student_discount_mentioned", 0)
            lines += ["", "## Discounts in imported orders", ""]
            if by_code:
                lines += ["| Code | Claimed | Verified via invoice register |", "|---|---:|---:|"]
                for code in sorted(by_code):
                    lines.append(f"| {code} | {by_code[code]} | {verified_by_code.get(code, 0)} |")
            else:
                lines.append("- No discount codes found in order remarks.")
            lines += [
                f"- Orders whose remark mentions a code not verifiable (no 2025 invoice register): {unverifiable_2025}",
                f"- Orders mentioning student discount (open policy - no percentage confirmed): {student_count}",
            ]

        ambiguous = swapped = 0
        for run in runs.values():
            for _key, value in iter_stats(run.stats):
                if _key == "ambiguous_dates":
                    ambiguous += value
                elif _key == "dates_swapped":
                    swapped += value
        lines += ["", "## Dates", "",
                  f"- Ambiguous day/month dates (both numbers 12 or less, read day-first as agreed): {ambiguous}",
                  f"- Swaps made (month-first text turned into day-first because the month was above 12): {swapped}"]

        lines += ["", "## Statistics per import", ""]
        for cmd, run in sorted(runs.items()):
            lines += [f"### {cmd} (run {run.run_id})", ""]
            for k, v in run.stats.items():
                if isinstance(v, (int, str)):
                    lines.append(f"- {k.replace('_', ' ')}: {v}")
            lines.append("")

        lines += ["## Issues left for humans (ImportIssue table)", "", "| File | Severity | Problem | Count |", "|---|---|---|---:|"]
        groups = Counter(ImportIssue.objects.filter(resolved=False).values_list("source_file", "severity", "problem"))
        order = {"error": 0, "warning": 1, "info": 2}
        for (src, sev, problem), n in sorted(groups.items(), key=lambda kv: (kv[0][0], order.get(kv[0][1], 9), -kv[1])):
            lines.append(f"| {src} | {sev} | {problem} | {n} |")
        by_sev = defaultdict(int)
        for (_, sev, _), n in groups.items():
            by_sev[sev] += n
        lines += ["", f"Totals: {by_sev['error']} errors, {by_sev['warning']} warnings, {by_sev['info']} info.", ""]

        out = settings.REPORTS_DIR
        out.mkdir(parents=True, exist_ok=True)
        path = out / "cleaning_report.md"
        path.write_text("\n".join(lines), encoding="utf-8")
        self.stdout.write(f"Report written to data/reports/{path.name} ({len(lines)} lines, counts only)")
