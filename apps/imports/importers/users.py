"""Import of the website members table from a phpMyAdmin dump (3d).

The SQL text is only PARSED (never executed). The password column is dropped immediately: imported people get an
unusable password and must set a new one.
"""
import re
from collections import Counter
from datetime import date
from pathlib import Path

from django.contrib.auth import get_user_model

from apps.accounts.models import Account
from apps.customers.models import Customer
from apps.orders.models import Order, Product

from ..common import IssueLog, clean_email, map_product, parse_date

SOURCE = "Website/users table export 2026-06-30.sql"
COLUMNS = ["id", "email", "password", "product", "start_date", "end_date", "active"]
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "0": "\0", "Z": "\x1a"}


def parse_values(text, table="users"):
    """Yield one list of Python values per tuple of the INSERT INTO `table` ... VALUES statement. NULL -> None."""
    m = re.search(r"INSERT\s+INTO\s+`?%s`?[^;]*?\bVALUES\b" % re.escape(table), text, re.I | re.S)
    if not m:
        raise ValueError("no INSERT statement found")
    i, n = m.end(), len(text)
    while i < n:
        while i < n and text[i] in " \t\r\n,":
            i += 1
        if i >= n or text[i] == ";":
            return
        if text[i] != "(":
            raise ValueError("unexpected character in VALUES list")
        i += 1
        row = []
        while True:
            while text[i] in " \t\r\n":
                i += 1
            if text[i] == "'":
                i += 1
                buf = []
                while True:
                    c = text[i]
                    if c == "\\":
                        buf.append(ESCAPES.get(text[i + 1], text[i + 1]))
                        i += 2
                    elif c == "'":
                        if text[i + 1:i + 2] == "'":
                            buf.append("'")
                            i += 2
                        else:
                            i += 1
                            break
                    else:
                        buf.append(c)
                        i += 1
                row.append("".join(buf))
            else:
                j = i
                while text[j] not in ",)":
                    j += 1
                token = text[i:j].strip()
                row.append(None if token.upper() == "NULL" else token)
                i = j
            while text[i] in " \t\r\n":
                i += 1
            if text[i] == ",":
                i += 1
                continue
            if text[i] == ")":
                i += 1
                break
            raise ValueError("malformed tuple")
        yield row


def dump_date(name):
    m = re.search(r"(\d{4}-\d{2}-\d{2})", name)
    return date.fromisoformat(m[1]) if m else date.today()


def run(raw_dir, run_id):
    path = Path(raw_dir) / SOURCE
    text = path.read_bytes().decode("latin1")  # phpMyAdmin dump in latin1; read only
    cutoff = dump_date(path.name)
    log = IssueLog(run_id, path.name)
    User = get_user_model()
    products = {p.code: p for p in Product.objects.all()}
    stats = Counter()
    email_count = Counter()
    rows = []
    for values in parse_values(text):
        values[2] = None  # never keep the password hash
        rows.append(values)
        email_count[clean_email(values[1])] += 1

    for values in rows:
        uid, email_raw, _, product_raw, start_raw, end_raw, active_raw = (values + [None] * 7)[:7]
        stats["rows"] += 1
        email = clean_email(email_raw)
        if not email or not str(uid).isdigit():
            stats["skipped"] += 1
            log.add(uid, "email", "", "email missing or invalid; row skipped", "error")
            continue
        product = products.get(map_product(product_raw) or "")
        if product is None:
            stats["unknown_product"] += 1
            log.add(uid, "product", product_raw, "unknown product; account kept without product", "warning")
        start, end = parse_date(start_raw), parse_date(end_raw)
        for field, raw, parsed in (("start_date", start_raw, start), ("end_date", end_raw, end)):
            if raw and parsed is None:
                stats["bad_date"] += 1
                log.add(uid, field, raw, "date not understood; left empty", "warning")
        active = str(active_raw) == "1"

        customer, new_customer = Customer.objects.get_or_create(email=email)
        stats["customers_created" if new_customer else "customers_existing"] += 1
        if customer.user_id is None and len(email) <= 150:
            user, user_created = User.objects.get_or_create(username=email, defaults={"email": email})
            if user_created:  # never touch an existing (e.g. staff) user's password
                user.set_unusable_password()
                user.save()
            customer.user = user
            customer.save(update_fields=["user"])

        _, created = Account.objects.update_or_create(
            legacy_user_id=int(uid),
            defaults=dict(
                customer=customer, product=product, start_date=start, end_date=end, active=active,
                seats_used=1, must_reset_password=True,
            ),
        )
        stats["accounts_created" if created else "accounts_updated"] += 1
        stats["active" if active else "inactive"] += 1
        if active and end and end < cutoff:
            stats["active_but_expired"] += 1
            log.add(uid, "end_date", end_raw, f"account is active but ended before {cutoff}", "warning")
        if active and end is None:
            stats["active_without_end_date"] += 1
        if email_count[email] > 1:
            stats["rows_with_repeated_email"] += 1
            log.add(uid, "email", "", "email appears more than once in the users table", "warning")
        if not Order.objects.filter(customer=customer).exists():
            stats["accounts_without_order"] += 1
            log.add(uid, "email", "", "no order found for this account's customer", "info")
    stats["emails_appearing_more_than_once"] = sum(1 for e, c in email_count.items() if e and c > 1)
    stats["issues_written"] = log.flush()
    stats["accounts_total"] = Account.objects.count()
    return dict(stats)
