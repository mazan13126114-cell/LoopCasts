from datetime import date, datetime
from decimal import Decimal

import openpyxl
import pytest
from django.core.management import call_command

from apps.courses.models import Course
from apps.imports.common import clean_email, map_country, map_product, parse_date, parse_decimal
from apps.imports.models import ImportIssue
from apps.orders.models import Order


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("05/01/2026", date(2026, 1, 5)),
        ("5-1-26", date(2026, 1, 5)),
        ("2026-01-05", date(2026, 1, 5)),
        ("05.01.2026", date(2026, 1, 5)),
        (datetime(2026, 1, 5, 13, 0), date(2026, 1, 5)),
        ("5 nov", date(2026, 11, 5)),
        ("12 mrt", date(2026, 3, 12)),
        ("03/25/2026", date(2026, 3, 25)),  # month-first: day-first impossible
        ("31/02/2026", None),
        ("garbage", None),
        (None, None),
    ],
)
def test_parse_date(raw, expected):
    assert parse_date(raw, default_year=2026) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [("180,29", "180.29"), ("€ 149", "149"), ("149.00", "149.00"), (39, "39"), ("1.234,56", "1234.56"), ("abc", None), ("", None)],
)
def test_parse_decimal(raw, expected):
    assert parse_decimal(raw) == (Decimal(expected) if expected else None)


def test_parse_decimal_never_returns_float():
    assert isinstance(parse_decimal(15.5), Decimal)


@pytest.mark.parametrize(
    "raw, code",
    [("BE", "BE"), ("Belgium", "BE"), ("belgie", "BE"), ("België", "BE"), ("B", "BE"), ("Nederland", "NL"), ("The Netherlands", "NL"),
     ("Frankrijk", "FR"), ("USA", "US"), ("United Kingdom", "GB"), ("España", "ES"), ("Atlantis", None)],
)
def test_map_country(raw, code):
    assert map_country(raw) == code


def test_clean_email():
    assert clean_email("  Foo@Example.COM ") == "foo@example.com"
    assert clean_email("foo@@example.com") == "foo@example.com"
    assert clean_email("foo@example,com") == "foo@example.com"
    assert clean_email("not an email") == ""


def test_map_product():
    assert map_product("Yearly subscription") == "yearly"
    assert map_product("Team licence") == "team"
    assert map_product("???") is None


def make_raw_dir(tmp_path):
    header = ["date", "name", "email", "company", "vat_number", "country", "product", "price_excl", "invoice_nr", "remark"]
    rows25 = [
        header,
        ["05/01/2025", "A", " A@Example.com ", "", "", "Belgie", "Yearly subscription", "€ 149", "2025-0001", None],
        ["2025-02-03", "B", "b@example.com", "Acme BV", "NL123456789B01", "Nederland", "Team licence", 599, "2025-0002", None],
        ["bad date", "C", "c@example.com", "", "", "USA", "Monthly subscription", 15, "2025-0003", None],
        ["04/03/2025", "D", "d@example.com", "Corp", "", "Atlantis", "Single course", "39,00", None, "course: Intro to Python"],
    ]
    rows26 = [header, ["5 nov", "E", "e@example.com", "", "", "BE", "Monthly subscription", 15, "waiting", None]]
    for rel, rows in (("ADMIN/orders 2025.xlsx", rows25), ("ADMIN (new)/orders 2026.xlsx", rows26),
                      ("ADMIN (new)/orders 2026 (Lotte's conflicted copy 2026-03-12).xlsx", rows26)):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "orders"
        for r in rows:
            ws.append(r)
        wb.save(path)
    return tmp_path


@pytest.mark.django_db
def test_import_orders_is_idempotent_and_correct(tmp_path):
    raw = make_raw_dir(tmp_path)
    Course.objects.create(title="Intro to Python", slug="intro-to-python")
    call_command("import_orders", raw_dir=str(raw), stdout=open(tmp_path / "out.txt", "w"))
    first = (Order.objects.count(), ImportIssue.objects.count())
    call_command("import_orders", raw_dir=str(raw), stdout=open(tmp_path / "out.txt", "w"))
    assert (Order.objects.count(), ImportIssue.objects.count()) == first
    assert Order.objects.count() == 4  # the bad-date row is skipped, not guessed

    a = Order.objects.get(customer__email="a@example.com")
    assert (a.vat_amount, a.total, a.status) == (Decimal("31.29"), Decimal("180.29"), "invoiced")
    b = Order.objects.get(customer__email="b@example.com")
    assert b.reverse_charge and b.vat_amount == Decimal("0.00")
    d = Order.objects.get(customer__email="d@example.com")
    assert d.course.title == "Intro to Python" and d.country == ""
    e = Order.objects.get(customer__email="e@example.com")
    assert e.order_date == date(2026, 11, 5) and e.invoice_nr == "" and e.status == "pending"
    problems = set(ImportIssue.objects.values_list("problem", flat=True))
    assert any("date not understood" in p for p in problems)
    assert any("unknown country" in p for p in problems)
    assert any("company without VAT" in p for p in problems)


@pytest.mark.django_db
def test_dry_run_saves_nothing(tmp_path):
    raw = make_raw_dir(tmp_path)
    call_command("import_orders", raw_dir=str(raw), dry_run=True, stdout=open(tmp_path / "out.txt", "w"))
    assert Order.objects.count() == 0 and ImportIssue.objects.count() == 0
