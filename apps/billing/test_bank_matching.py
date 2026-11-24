from datetime import date
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.accounts.models import Account
from apps.billing.matching import OpenInvoiceIndex, name_similarity, suggest
from apps.billing.models import Invoice, Payment
from apps.billing.reference import reference_for_invoice
from apps.billing.services import create_invoice
from apps.customers.models import Customer
from apps.orders.models import Order, Product

pytestmark = pytest.mark.django_db
D = Decimal


@pytest.fixture(autouse=True)
def isolate(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


def invoice(name, email, total="180.29", excl="149.00", vat="31.29", code="yearly", number=None):
    c = Customer.objects.create(email=email, name=name, country="BE")
    o = Order.objects.create(customer=c, product=Product.objects.get(code=code), order_date=date(2026, 7, 1), country="BE", price_excl=D(excl),
                             vat_rate=D("21"), vat_amount=D(vat), total=D(total), status="pending", source="web")
    inv = create_invoice(o, today=date(2026, 7, 1))
    if number:
        Invoice.objects.filter(pk=inv.pk).update(number=number)
        inv.refresh_from_db()
    return inv


def test_name_similarity():
    assert name_similarity("Jan Peeters", "PEETERS JAN BV") >= 0.9
    assert name_similarity("Jan", "Jan Peeters") < 0.9
    assert name_similarity("Sofie Peeters", "Thomas Maes") < 0.6


def test_reference_in_message_matches():
    inv = invoice("Sofie Peeters", "s@example.com")
    s = suggest(D("180.29"), f"payment {reference_for_invoice(inv.number)}", "Someone Else", OpenInvoiceIndex())
    assert (s.status, s.method, s.invoice.pk, s.wrong_amount) == ("matched", "reference", inv.pk, False)


def test_invoice_number_in_message_and_price_without_vat():
    inv = invoice("Sofie Peeters", "s@example.com")
    s = suggest(D("149.00"), f"invoice {inv.number} thanks", "X", OpenInvoiceIndex())
    assert (s.status, s.wrong_amount) == ("matched", True)
    s = suggest(D("100.00"), f"invoice {inv.number}", "X", OpenInvoiceIndex())
    assert s.status == "uncertain" and "amount" in s.reason


def test_number_of_a_paid_or_unknown_invoice_is_unmatched():
    s = suggest(D("180.29"), "invoice 2026-0999", "X", OpenInvoiceIndex())
    assert s.status == "unmatched"


def test_exact_amount_plus_name():
    inv = invoice("Sofie Peeters", "s@example.com")
    invoice("Thomas Maes", "t@example.com", total="47.19", excl="39.00", vat="8.19", code="single")
    idx = OpenInvoiceIndex()
    assert suggest(D("180.29"), "", "SOFIE PEETERS", idx).status == "matched"
    assert suggest(D("180.29"), "", "S. Peeters", idx).status == "uncertain"
    assert suggest(D("180.29"), "", "Completely Other", idx).status == "unmatched"
    assert suggest(D("999.00"), "", "Sofie Peeters", idx).status == "unmatched"


def csv_file(lines):
    head = "Rekeningnummer;Datum;Bedrag;Munt;Naam tegenpartij;Rekening tegenpartij;Vrije mededeling;Saldo\n"
    return SimpleUploadedFile("kbc.csv", (head + "\n".join(lines) + "\n").encode("utf-8"), content_type="text/csv")


def test_bank_pages_are_staff_only(client, django_user_model):
    assert client.get(reverse("bank_upload")).status_code == 302
    django_user_model.objects.create_user("cust", "c@example.com", "pw-123456-xx")
    client.login(username="cust", password="pw-123456-xx")
    assert client.get(reverse("bank_upload")).status_code == 302  # not staff


def test_upload_review_and_confirm_flow(admin_client):
    a = invoice("Sofie Peeters", "s@example.com")
    b = invoice("Thomas Maes", "t@example.com")
    c = invoice("Nina Claes", "n@example.com")
    lines = [
        f"BE00;05/07/2026;180,29;EUR;Someone;BE11;{reference_for_invoice(a.number)};1,00",   # matched by reference
        "BE00;06/07/2026;149,00;EUR;Thomas Maes;BE22;" + b.number + ";1,00",                  # price without VAT -> wrong amount
        "BE00;07/07/2026;180,29;EUR;N. Claes;BE33;;1,00",                                     # uncertain? two invoices share 180.29
        "BE00;08/07/2026;12,34;EUR;Nobody;BE44;random;1,00",                                  # unmatched
        "BE00;09/07/2026;-50,00;EUR;Landlord;BE55;rent;1,00",                                 # outgoing, skipped
    ]
    resp = admin_client.post(reverse("bank_upload"), {"file": csv_file(lines)})
    assert resp.status_code == 302
    batch = resp.url.rstrip("/").split("/")[-1]
    page = admin_client.get(resp.url)
    assert page.status_code == 200
    assert Payment.objects.filter(upload_batch=batch).count() == 4  # outgoing skipped
    groups = page.context["groups"]
    assert (len(groups["matched"]), len(groups["uncertain"]), len(groups["unmatched"])) == (2, 1, 1)

    confirm = reverse("bank_confirm", kwargs={"batch": batch})
    admin_client.post(confirm, {"all_matched": "1"})
    a.refresh_from_db(); b.refresh_from_db(); c.refresh_from_db()
    assert (a.status, b.status, c.status) == ("paid", "paid_wrong_amount", "open")
    assert a.paid_date == date(2026, 7, 5)
    assert Account.objects.filter(active=True).count() == 2  # accounts activated on confirmation
    assert set(Payment.objects.exclude(matched_invoice=None).values_list("match_method", flat=True)) == {"reference"}

    # the uncertain one: staff confirms invoice c manually (typed number)
    p = Payment.objects.get(counterparty_name="N. Claes")
    admin_client.post(confirm, {"payment_id": p.pk, "invoice_number": c.number})
    c.refresh_from_db(); p.refresh_from_db()
    assert c.status == "paid" and p.matched_invoice_id == c.pk and p.match_method in ("amount_name", "manual")

    # re-upload of the same file creates no duplicates and shows nothing left that is already matched
    resp = admin_client.post(reverse("bank_upload"), {"file": csv_file(lines)})
    assert Payment.objects.count() == 4
    groups = admin_client.get(resp.url).context["groups"]
    assert len(groups["matched"]) == 0 and len(groups["unmatched"]) == 1


def test_wrong_file_is_rejected(admin_client):
    bad = SimpleUploadedFile("x.csv", b"a,b,c\n1,2,3\n")
    resp = admin_client.post(reverse("bank_upload"), {"file": bad}, follow=True)
    assert b"Cannot read this file" in resp.content and Payment.objects.count() == 0


def test_confirm_requires_exactly_one_open_invoice(admin_client):
    a = invoice("Sofie Peeters", "s@example.com")
    resp = admin_client.post(reverse("bank_upload"), {"file": csv_file(["BE00;05/07/2026;5,00;EUR;X;BE11;hi;1,00"])})
    batch = resp.url.rstrip("/").split("/")[-1]
    p = Payment.objects.get()
    out = admin_client.post(reverse("bank_confirm", kwargs={"batch": batch}), {"payment_id": p.pk, "invoice_number": "2099-0001"}, follow=True)
    assert b"exactly one open invoice" in out.content
    assert Invoice.objects.get(pk=a.pk).status == "open"


def test_one_invoice_goes_to_one_payment_and_not_to_a_payment_before_its_date():
    from apps.billing.matching import resolve_conflicts
    inv = invoice("Sofie Peeters", "s@example.com")  # issued 2026-07-01
    idx = OpenInvoiceIndex()
    early = Payment.objects.create(booking_date=date(2026, 6, 1), amount=D("180.29"), counterparty_name="Sofie Peeters", line_hash="a")
    near = Payment.objects.create(booking_date=date(2026, 7, 3), amount=D("180.29"), counterparty_name="Sofie Peeters", line_hash="b")
    later = Payment.objects.create(booking_date=date(2026, 8, 3), amount=D("180.29"), counterparty_name="Sofie Peeters", line_hash="c")
    assert suggest(early.amount, "", early.counterparty_name, idx, early.booking_date).status == "unmatched"  # before the invoice existed
    pairs = [(p, suggest(p.amount, "", p.counterparty_name, idx, p.booking_date)) for p in (near, later)]
    resolved = dict((p.line_hash, s.status) for p, s in resolve_conflicts(pairs))
    assert resolved == {"b": "matched", "c": "unmatched"}
