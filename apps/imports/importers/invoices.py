"""Import of the invoice register 'Facturen 2026.xlsx' (3b).

Payment status is the FILL COLOUR of the first cell of each row. What each colour means is
stored in the MappingRule table (seed: green 92D050 = paid, orange FFC000 = paid but wrong amount, no fill = open).
"""
from collections import Counter
from decimal import Decimal
from pathlib import Path

import openpyxl

from apps.billing.models import Invoice
from apps.billing.numbering import find_gaps_and_duplicates
from apps.billing.vat import calculate_vat, round_money
from apps.customers.models import Customer
from apps.orders.models import Order

from ..columns import pick, resolve_columns
from ..common import IssueLog, count_date_reading, clean_email, parse_date, parse_decimal, status_for_fill

SOURCE = "ADMIN (new)/Facturen 2026.xlsx"


def status_from_fill(cell):
    """(status, colour). The meaning of each colour is a MappingRule (field 'fill_colour'); unknown colour -> ('open', colour)."""
    fill = cell.fill
    if fill is None or fill.fill_type != "solid":
        return status_for_fill("none") or "open", ""
    rgb = fill.fgColor.rgb if fill.fgColor.type == "rgb" else f"theme{fill.fgColor.theme}"
    return status_for_fill(rgb) or "open", rgb


def money(value):
    d = parse_decimal(value)
    return None if d is None else round_money(d)


def expected_vat(amount, customer, order):
    """VAT that the rules give for this invoice, or None if the customer's country is unknown."""
    if order is not None:
        country, vat_nr, company = order.country, order.customer.vat_number, bool(order.customer.company)
    elif customer is not None:
        country, vat_nr, company = customer.country, customer.vat_number, bool(customer.company)
    else:
        return None
    if not country:
        return None
    return calculate_vat(amount, country, vat_nr, is_company=company)


def import_sheet(ws, sheet_name, run_id, log, stats):
    seen = Counter()
    numbers = []
    orders_by_nr = {}
    for o in Order.objects.exclude(invoice_nr="").select_related("customer"):
        orders_by_nr.setdefault(o.invoice_nr, []).append(o)

    is_monthly = sheet_name == "monthly"
    rows = ws.iter_rows()
    cols = resolve_columns("invoices_monthly" if is_monthly else "invoices_2026", [c.value for c in next(rows, ())],
                           f"{SOURCE.rsplit('/', 1)[-1]}, sheet '{sheet_name}'")
    for rownum, row in enumerate(rows, start=2):
        values = [c.value for c in row]
        if not any(v not in (None, "") for v in values):
            continue
        v = {name_: pick(values, idx) for name_, idx in cols.items()}
        seen["rows"] += 1
        count_date_reading(seen, v["date"])
        number = str(v["invoice_nr"] or "").strip()
        issue_date = parse_date(v["date"], 2026)
        if not number or issue_date is None:
            log.add(rownum, "invoice_nr/date", f"{v['invoice_nr']} | {v['date']}", "invoice number or date missing/not understood; row skipped", "error")
            seen["skipped"] += 1
            continue
        if is_monthly:
            name, email, excl, vat, total = v["customer"], clean_email(v["email"]), money(v["amount_excl"]), money(v["vat"]), money(v["total"])
            remark = ""
        else:
            name, email, excl, vat, total, remark = v["customer"], "", money(v["amount_excl"]), money(v["vat"]), money(v["total"]), v["remark"]
        if None in (excl, vat, total):
            log.add(rownum, "amounts", f"{v['amount_excl']} | {v['vat']} | {v['total']}", "amount not understood; row skipped", "error")
            seen["skipped"] += 1
            continue
        numbers.append(number)

        status, colour = status_from_fill(row[0])
        if colour and status_for_fill(colour) is None:
            log.add(rownum, "fill colour", colour, "unknown fill colour; treated as open (add a rule on the Fix import issues page)", "warning")
            seen["unknown_colour"] += 1
        seen[f"status_{status}"] += 1

        customer, order = None, None
        if email:
            customer, _ = Customer.objects.get_or_create(email=email, defaults={"name": str(name or "")[:200]})
        if not is_monthly:
            candidates = orders_by_nr.get(number, [])
            if len(candidates) == 1:
                order = candidates[0]
                customer = order.customer
                seen["linked_to_order"] += 1
            elif not candidates:
                seen["no_order_found"] += 1
                log.add(rownum, "invoice_nr", number, "no order with this invoice number", "warning")
            else:
                seen["ambiguous_order"] += 1
                log.add(rownum, "invoice_nr", number, "several orders have this invoice number; not linked", "warning")

        if vat + excl != total:
            seen["total_not_sum"] += 1
            log.add(rownum, "total", f"{excl}+{vat}!={total}", "amount + VAT is not equal to total in the register", "warning")
        exp = expected_vat(excl, customer, order)
        if exp is None:
            seen["vat_not_checkable"] += 1
        elif exp.vat_amount != vat:
            seen["vat_mismatch"] += 1
            log.add(rownum, "vat", f"register {vat}, rules {exp.vat_amount}", "VAT in the register differs from the VAT rules", "warning")

        if remark:
            seen["with_remark"] += 1
        _, created = Invoice.objects.update_or_create(
            legacy_reference=f"{sheet_name}:{rownum}",
            defaults=dict(
                number=number, order=order, customer=customer, customer_name_snapshot=str(name or "")[:200],
                issue_date=issue_date, amount_excl=excl, vat=vat, total=total, status=status,
                legacy_colour=colour, legacy_sheet=sheet_name, remark=str(remark or ""),
            ),
        )
        seen["created" if created else "updated"] += 1
        if status in ("paid", "paid_wrong_amount") and order is not None and order.status != "paid":
            order.status = "paid"
            order.save(update_fields=["status"])

    gaps, dups = find_gaps_and_duplicates(numbers) if not is_monthly else ([], [])
    for n in dups:
        log.add("", "invoice_nr", n, "duplicate invoice number in the register", "error")
    for n in gaps:
        log.add("", "invoice_nr", n, "invoice number missing (gap) in the register", "warning")
    seen["duplicate_numbers"] = len(dups)
    seen["gaps"] = len(gaps)
    stats["sheets"][sheet_name] = dict(seen)
    if not is_monthly:
        stats["duplicate_invoice_numbers"] = dups
        stats["missing_invoice_numbers"] = gaps


def verify_claimed_discounts():
    """For claimed_unverified orders that have an invoice in the register, confirm the discount when the
    invoice amount_excl differs from the product list price.  Returns count of orders now set to applied_known."""
    orders = (
        Order.objects.filter(discount_status="claimed_unverified")
        .exclude(invoice_nr="")
        .select_related("product")
    )
    inv_map = {
        inv.number: inv
        for inv in Invoice.objects.filter(number__in=orders.values_list("invoice_nr", flat=True))
    }
    verified = 0
    for order in orders:
        inv = inv_map.get(order.invoice_nr)
        if inv is None:
            continue
        list_price = order.product.price_excl
        disc_amount = list_price - inv.amount_excl
        if disc_amount > 0:
            order.discount_status = "applied_known"
            order.discount_amount = disc_amount
            order.save(update_fields=["discount_status", "discount_amount"])
            verified += 1
    return verified


def run(raw_dir, run_id):
    wb = openpyxl.load_workbook(Path(raw_dir) / SOURCE, data_only=True)
    log = IssueLog(run_id, Path(SOURCE).name)
    stats = {"sheets": {}}
    for name in ("2026", "monthly"):
        import_sheet(wb[name], name, run_id, log, stats)
    stats["issues_written"] = log.flush()
    stats["invoices_total"] = Invoice.objects.count()
    stats["discounts_verified_from_invoices"] = verify_claimed_discounts()
    return stats
