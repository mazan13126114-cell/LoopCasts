import threading
from decimal import Decimal

import pytest
from django.db import connection

from apps.billing import numbering
from apps.billing.models import Invoice
from apps.billing.reference import (
    check_digits, invoice_number_from_reference, make_reference, parse_reference, reference_for_invoice,
)
from apps.billing.vat import calculate_vat, round_money

D = Decimal


@pytest.mark.parametrize(
    "price, vat, total",
    [("149.00", "31.29", "180.29"), ("15.00", "3.15", "18.15"), ("599.00", "125.79", "724.79"), ("39.00", "8.19", "47.19")],
)
def test_belgian_examples(price, vat, total):
    r = calculate_vat(D(price), "BE")
    assert (r.vat_amount, r.total, r.reverse_charge) == (D(vat), D(total), False)


def test_eu_private_pays_21():
    r = calculate_vat(D("149.00"), "NL", "", is_company=False)
    assert r.vat_rate == D("21.00") and r.total == D("180.29") and not r.reverse_charge


def test_eu_company_with_vat_is_reverse_charge():
    r = calculate_vat(D("149.00"), "NL", "NL123456789B01")
    assert r.vat_amount == D("0.00") and r.total == D("149.00") and r.reverse_charge


def test_eu_company_without_vat_number_pays_21():
    r = calculate_vat(D("149.00"), "DE", "", is_company=True)
    assert r.vat_rate == D("21.00") and not r.reverse_charge


def test_belgian_company_pays_21():
    assert calculate_vat(D("149.00"), "BE", "BE0123456789").vat_amount == D("31.29")


def test_outside_eu_is_zero():
    r = calculate_vat(D("149.00"), "US", "")
    assert r.vat_amount == D("0.00") and r.total == D("149.00") and not r.reverse_charge


def test_rounding_half_up():
    assert round_money(D("0.125")) == D("0.13")
    assert round_money(D("0.135")) == D("0.14")
    assert round_money(D("2.675")) == D("2.68")  # float rounding would give 2.67


def test_check_digits():
    assert check_digits(0) == 97
    assert check_digits(97) == 97
    assert check_digits(20260029) == 27


def test_reference_format_and_example():
    assert make_reference(0) == "+++000/0000/00097+++"
    assert make_reference(1234567890) == "+++123/4567/89002+++"


def test_parse_reference_finds_valid_only():
    ref = make_reference(20260029)
    assert parse_reference(f"payment {ref} thanks") == ref.strip("+").replace("/", "")
    assert parse_reference("+++123/4567/89001+++") is None  # wrong check digits


def test_invoice_reference_roundtrip():
    ref = reference_for_invoice("2026-0029")
    assert invoice_number_from_reference(parse_reference(ref)) == "2026-0029"


def test_gaps_and_duplicates():
    nums = ["2026-0001", "2026-0002", "2026-0002", "2026-0005"]
    gaps, dups = numbering.find_gaps_and_duplicates(nums)
    assert gaps == ["2026-0003", "2026-0004"] and dups == ["2026-0002"]


@pytest.mark.django_db
def test_numbers_are_consecutive():
    assert [numbering.next_invoice_number(2026) for _ in range(3)] == ["2026-0001", "2026-0002", "2026-0003"]
    assert numbering.next_invoice_number(2027) == "2027-0001"


@pytest.mark.django_db
def test_counter_starts_after_existing_invoices():
    Invoice.objects.create(number="2026-0010", issue_date="2026-01-01", amount_excl=D("1"), vat=D("0"), total=D("1"))
    assert numbering.next_invoice_number(2026) == "2026-0011"


@pytest.mark.django_db(transaction=True)
def test_two_simultaneous_requests_get_different_numbers():
    results, errors = [], []
    barrier = threading.Barrier(2)

    def worker():
        try:
            barrier.wait()
            results.append(numbering.next_invoice_number_retry(2026))
        except Exception as e:  # pragma: no cover
            errors.append(e)
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    assert sorted(results) == ["2026-0001", "2026-0002"]
