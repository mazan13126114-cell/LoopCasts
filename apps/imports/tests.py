from datetime import date, datetime
from decimal import Decimal

import openpyxl
import pytest
from django.core.management import call_command

from apps.courses.models import Course
from apps.imports.common import clean_email, map_country, map_product, parse_date, parse_decimal
from apps.imports.models import ImportIssue
from apps.orders.models import Order


pytestmark = pytest.mark.django_db  # cleaning functions read their rules (countries, months, ...) from the database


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


# ------------------------------------------------------------------ 3b invoices

from openpyxl.styles import PatternFill  # noqa: E402

from apps.billing.models import Invoice  # noqa: E402


def make_invoice_book(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "2026"
    ws.append(["invoice_nr", "date", "customer", "amount_excl", "vat", "total", "remark"])
    ws.append(["2025-0001", "05/01/2026", "A", "149,00", "31,29", "180,29", None])  # green, ok
    ws.append(["2025-0002", datetime(2026, 1, 6), "B", 149, 31.29, 180.29, None])  # orange, wrong VAT? B is NL company -> 0
    ws.append(["2025-0004", "2026-01-08", "C", 15, 3.15, 18.15, None])  # open, gap 0003
    ws.append(["2025-0004", "2026-01-09", "C", 15, 3.15, 18.15, None])  # duplicate number
    for row, colour in ((2, "0092D050"), (3, "00FFC000")):
        ws.cell(row=row, column=1).fill = PatternFill("solid", fgColor=colour)
    mo = wb.create_sheet("monthly")
    mo.append(["invoice_nr", "date", "customer", "email", "amount_excl", "vat", "total"])
    mo.append(["M26-01-001", datetime(2026, 1, 31), "M", " M@Example.com", 15, 3.15, 18.15])
    path = tmp_path / "ADMIN (new)" / "Facturen 2026.xlsx"
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


@pytest.mark.django_db
def test_import_invoices_colours_gaps_duplicates_and_idempotency(tmp_path):
    raw = make_raw_dir(tmp_path)
    make_invoice_book(tmp_path)
    out = open(tmp_path / "o.txt", "w")
    call_command("import_orders", raw_dir=str(raw), stdout=out)
    call_command("import_invoices", raw_dir=str(raw), stdout=out)
    before = Invoice.objects.count()
    call_command("import_invoices", raw_dir=str(raw), stdout=out)
    assert Invoice.objects.count() == before == 5

    statuses = dict(Invoice.objects.filter(legacy_sheet="2026").order_by("legacy_reference").values_list("legacy_reference", "status"))
    assert statuses["2026:2"] == "paid" and statuses["2026:3"] == "paid_wrong_amount" and statuses["2026:4"] == "open"
    inv1 = Invoice.objects.get(legacy_reference="2026:2")
    assert inv1.total == Decimal("180.29") and inv1.order.customer.email == "a@example.com"
    assert inv1.order.status == "paid"
    from apps.imports.models import ImportRun
    s = ImportRun.objects.get(command="import_invoices").stats
    assert s["missing_invoice_numbers"] == ["2025-0003"] and s["duplicate_invoice_numbers"] == ["2025-0004"]
    assert s["sheets"]["2026"]["vat_mismatch"] == 1  # invoice 0002 is a NL company: reverse charge, register says 31.29


# ------------------------------------------------------------------ 3c bank

from apps.billing.models import Payment  # noqa: E402


@pytest.mark.django_db
def test_import_bank_incoming_only_idempotent_no_balance(tmp_path):
    p = tmp_path / "ADMIN (new)" / "bank" / "KBC export 2026-01-01 to 2026-06-30.csv"
    p.parent.mkdir(parents=True)
    p.write_text(
        "Rekeningnummer;Datum;Bedrag;Munt;Naam tegenpartij;Rekening tegenpartij;Vrije mededeling;Saldo\n"
        "BE00;05/01/2026;180,29;EUR;Alice;BE11;2026-0001 thanks;10000,00\n"
        "BE00;05/01/2026;180,29;EUR;Alice;BE11;2026-0001 thanks;10180,29\n"   # same line twice, different balance
        "BE00;06/01/2026;-50,00;EUR;Supplier;BE22;rent;9000,00\n"
        "BE00;07/01/2026;15,00;EUR;Bob;BE33;;9015,00\n",
        encoding="utf-8",
    )
    out = open(tmp_path / "o.txt", "w")
    call_command("import_bank", raw_dir=str(tmp_path), stdout=out)
    call_command("import_bank", raw_dir=str(tmp_path), stdout=out)
    assert Payment.objects.count() == 3  # outgoing skipped; identical lines kept apart; no duplicates on re-run
    pay = Payment.objects.get(counterparty_name="Bob")
    assert pay.amount == Decimal("15.00") and pay.booking_date == date(2026, 1, 7) and pay.message == ""
    assert not hasattr(pay, "balance")


# ------------------------------------------------------------------ 3d users

from django.contrib.auth import get_user_model  # noqa: E402

from apps.accounts.models import Account  # noqa: E402
from apps.imports.importers.users import parse_values  # noqa: E402


def test_sql_parser_handles_quotes_commas_null_and_never_executes():
    sql = (
        "CREATE TABLE `users` (`id` int);\n"
        "INSERT INTO `users` (`id`, `email`, `password`) VALUES\n"
        "(1, 'a@x.com', 'it''s, (tricky)', NULL),\n"
        r"(2, 'b@x.com', 'back\\slash \'quoted\'', '2026-01-01');" "\n"
        "DROP TABLE `users`;\n"
    )
    assert list(parse_values(sql)) == [
        ["1", "a@x.com", "it's, (tricky)", None],
        ["2", "b@x.com", "back\\slash 'quoted'", "2026-01-01"],
    ]


@pytest.mark.django_db
def test_import_users_ignores_password_and_reports_expired_and_duplicates(tmp_path):
    p = tmp_path / "Website" / "users table export 2026-06-30.sql"
    p.parent.mkdir(parents=True)
    p.write_text(
        "INSERT INTO `users` (`id`, `email`, `password`, `product`, `start_date`, `end_date`, `active`) VALUES\n"
        "(1, 'A@x.com', 'd41d8cd98f00b204e9800998ecf8427e', 'yearly', '2025-01-01', '2025-12-31', 1),\n"
        "(2, 'a@x.com', 'd41d8cd98f00b204e9800998ecf8427e', 'monthly', '2026-01-01', NULL, 1),\n"
        "(3, 'c@x.com', 'd41d8cd98f00b204e9800998ecf8427e', 'team', '2026-01-01', '2027-01-01', 0);\n",
        encoding="latin1",
    )
    out = open(tmp_path / "o.txt", "w")
    for _ in range(2):
        call_command("import_users", raw_dir=str(tmp_path), stdout=out)
    assert Account.objects.count() == 3
    assert get_user_model().objects.count() == 2
    assert not any(u.has_usable_password() for u in get_user_model().objects.all())
    assert Account.objects.filter(must_reset_password=True).count() == 3
    from apps.imports.models import ImportRun
    s = ImportRun.objects.get(command="import_users").stats
    assert s["active_but_expired"] == 1 and s["emails_appearing_more_than_once"] == 1


# ------------------------------------------------------------------ 3e courses

from apps.courses.models import Video  # noqa: E402
from apps.imports.importers.courses import parse_duration_minutes  # noqa: E402


@pytest.mark.parametrize(
    "raw, minutes",
    [("1h20", 80), ("55 min", 55), ("55min", 55), ("1:45:00", 105), ("1h 20", 80), ("80", 80), (80, 80), ("2h", 120), ("?", None), (None, None)],
)
def test_parse_duration_minutes(raw, minutes):
    assert parse_duration_minutes(raw) == minutes


@pytest.mark.django_db
def test_import_courses_levels_privacy_and_idempotency(tmp_path):
    d = tmp_path / "Courses"
    d.mkdir()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "catalogue"
    ws.append(["title", "level", "videos", "total_duration", "status", "published", "single_price"])
    ws.append(["Intro to Python", "Easy", 2, "1h20", "live", "05/01/2026", 39])
    ws.append(["Advanced SQL", "EXPERT", "3", "?", "retired", datetime(2025, 3, 1), None])
    ws.append(["Lonely Course", None, 1, "55 min", "draft", None, 39])
    wb.save(d / "course catalogue.xlsx")
    (d / "vimeo export 2026-06-30.csv").write_text(
        "video_id,title,folder,duration_seconds,privacy,embed_domains,has_description,has_chapters,has_captions,uploaded\n"
        "111,Lesson 1,Intro to Python,300,disable,x.com,True,False,False,2026-01-01\n"
        "222,Lesson 2,intro to python,400,anybody,x.com,True,True,False,2026-01-02\n"
        "333,Lesson 3,Advanced SQL,500,disable,x.com,False,False,False,2026-01-03\n",
        encoding="utf-8",
    )
    out = open(tmp_path / "o.txt", "w")
    for _ in range(2):
        call_command("import_courses", raw_dir=str(tmp_path), stdout=out)
    assert Course.objects.count() == 3 and Video.objects.count() == 3
    py = Course.objects.get(title="Intro to Python")
    assert (py.level, py.duration_minutes, py.published, py.status) == ("beginner", 80, date(2026, 1, 5), "live")
    assert Course.objects.get(title="Advanced SQL").level == "advanced"
    assert Course.objects.get(title="Advanced SQL").duration_minutes is None
    assert py.videos.count() == 2
    from apps.imports.models import ImportRun
    s = ImportRun.objects.get(command="import_courses").stats
    assert s["videos_public_by_mistake"] == 1 and s["catalogue_courses_without_vimeo_folder"] == 1 and s["videos_with_captions"] == 0


# ------------------------------------------------------------------ 3f newsletter

from apps.customers.models import Customer  # noqa: E402
from apps.marketing.models import NewsletterContact  # noqa: E402


def test_clean_email_safe_repairs_only():
    assert clean_email("mailto:a@x.com;") == "a@x.com"
    assert clean_email("<a@x.com>") == "a@x.com"
    assert clean_email("no-at-sign.com") == ""
    assert clean_email("a@nodot") == ""


@pytest.mark.django_db
def test_import_newsletter_dedupes_unsubscribes_and_flags_customers(tmp_path):
    (tmp_path / "Marketing").mkdir()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "list"
    ws.append(["email", "first name", "added", "sent?"])
    ws.append([" Ann@X.com ", "Ann", datetime(2025, 5, 1), "x"])
    ws.append(["ann@x.com", None, datetime(2025, 1, 1), None])  # duplicate: merged
    ws.append(["bob@x.com", "Bob", None, "x"])
    ws.append(["carol@x.com", "Carol", None, None])
    wb.save(tmp_path / "Marketing" / "newsletter list MASTER.xlsx")
    eml = tmp_path / "Mail exports" / "yasmine-inbox (unsubscribe replies)"
    eml.mkdir(parents=True)
    (eml / "0001.eml").write_bytes(
        b"From: Bob <BOB@x.com>\nTo: info@loopcasts.test\nSubject: Uitschrijven\nDate: Tue, 10 Mar 2026 09:00:00 +0100\n"
        b"Content-Type: text/plain; charset=utf-8\nContent-Transfer-Encoding: quoted-printable\n\nGraag uitschrijven, met dank. Caf=C3=A9\n"
    )
    (eml / "0002.eml").write_bytes(
        b"From: stranger@y.com\nSubject: Unsubscribe\nDate: Wed, 11 Mar 2026 09:00:00 +0100\n\nPlease unsubscribe me\n"
    )
    Customer.objects.create(email="carol@x.com")
    out = open(tmp_path / "o.txt", "w")
    for _ in range(2):
        call_command("import_newsletter", raw_dir=str(tmp_path), stdout=out)
    assert NewsletterContact.objects.count() == 4
    ann = NewsletterContact.objects.get(email="ann@x.com")
    assert ann.first_name == "Ann" and ann.added == date(2025, 1, 1) and ann.on_send_list
    bob = NewsletterContact.objects.get(email="bob@x.com")
    assert bob.consent_status == "unsubscribed" and bob.unsubscribed_at == date(2026, 3, 10)
    assert NewsletterContact.objects.get(email="stranger@y.com").consent_status == "unsubscribed"
    assert NewsletterContact.objects.get(email="carol@x.com").is_customer
    from apps.imports.models import ImportRun
    s = ImportRun.objects.get(command="import_newsletter").stats
    assert s["list_duplicates_removed"] == 1 and s["unsubscribers_on_list"] == 1 and s["unsubscribers_still_on_send_list"] == 1


# ------------------------------------------------------------------ 3g import_all and cleaning report

from django.conf import settings  # noqa: E402

from apps.imports.models import ImportRun  # noqa: E402


@pytest.mark.django_db
def test_cleaning_report_has_counts_but_no_personal_data(tmp_path, settings):
    settings.REPORTS_DIR = tmp_path
    ImportIssue.objects.create(run_id="r", source_file="f.xlsx", row_ref="2", field="email", raw_value="secret.person@example.com",
                               problem="email missing or invalid; row skipped", severity="error")
    ImportRun.objects.create(command="import_bank", run_id="r", stats={"lines": 1486, "incoming": 1450})
    call_command("cleaning_report", stdout=open(tmp_path / "o.txt", "w"))
    text = (tmp_path / "cleaning_report.md").read_text(encoding="utf-8")
    assert "@" not in text and "secret" not in text
    assert "| Bank lines | 1486 | 1486 | OK |" in text
    assert "| f.xlsx | error | email missing or invalid; row skipped | 1 |" in text


@pytest.mark.django_db
def test_import_all_dry_run_rolls_back_everything(tmp_path):
    make_raw_dir(tmp_path)
    make_invoice_book(tmp_path)
    (tmp_path / "Courses").mkdir()
    wb = openpyxl.Workbook()
    wb.active.title = "catalogue"
    wb.active.append(["title", "level", "videos", "total_duration", "status", "published", "single_price"])
    wb.save(tmp_path / "Courses" / "course catalogue.xlsx")
    (tmp_path / "Courses" / "vimeo export 2026-06-30.csv").write_text(
        "video_id,title,folder,duration_seconds,privacy,embed_domains,has_description,has_chapters,has_captions,uploaded\n", encoding="utf-8")
    bank = tmp_path / "ADMIN (new)" / "bank"
    bank.mkdir(parents=True)
    (bank / "KBC export 2026-01-01 to 2026-06-30.csv").write_text(
        "Rekeningnummer;Datum;Bedrag;Munt;Naam tegenpartij;Rekening tegenpartij;Vrije mededeling;Saldo\n"
        "BE00;05/01/2026;18,15;EUR;Alice;BE11;hi;1,00\n", encoding="utf-8")
    (tmp_path / "Website").mkdir()
    (tmp_path / "Website" / "users table export 2026-06-30.sql").write_text(
        "INSERT INTO `users` (`id`, `email`, `password`, `product`, `start_date`, `end_date`, `active`) VALUES\n"
        "(1, 'u@x.com', 'x', 'yearly', '2026-01-01', '2026-12-31', 1);\n", encoding="latin1")
    (tmp_path / "Marketing").mkdir()
    wb = openpyxl.Workbook()
    wb.active.title = "list"
    wb.active.append(["email", "first name", "added", "sent?"])
    wb.active.append(["n@x.com", "N", None, None])
    wb.save(tmp_path / "Marketing" / "newsletter list MASTER.xlsx")
    (tmp_path / "Mail exports" / "yasmine-inbox (unsubscribe replies)").mkdir(parents=True)

    out = open(tmp_path / "o.txt", "w")
    call_command("import_all", raw_dir=str(tmp_path), dry_run=True, stdout=out)
    assert Order.objects.count() == 0 and Payment.objects.count() == 0 and Account.objects.count() == 0
    call_command("import_all", raw_dir=str(tmp_path), stdout=out)
    counts = (Order.objects.count(), Invoice.objects.count(), Payment.objects.count(), Account.objects.count())
    call_command("import_all", raw_dir=str(tmp_path), stdout=out)
    assert counts == (Order.objects.count(), Invoice.objects.count(), Payment.objects.count(), Account.objects.count())
    assert counts[2] == 1 and counts[3] == 1


# ------------------------------------------------------------------ 6a editable rules

from apps.imports.models import MappingRule  # noqa: E402

ORDER_HEADER = ["date", "name", "email", "company", "vat_number", "country", "product", "price_excl", "invoice_nr", "remark"]


def write_orders_book(tmp_path, rows, header=None, year_file="ADMIN/orders 2025.xlsx"):
    for rel in ("ADMIN/orders 2025.xlsx", "ADMIN (new)/orders 2026.xlsx", "ADMIN (new)/orders 2026 (Lotte's conflicted copy 2026-03-12).xlsx"):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "orders"
        ws.append(header or ORDER_HEADER)
        if rel == year_file:
            for r in rows:
                ws.append(r)
        wb.save(path)


def run_orders(tmp_path):
    call_command("import_orders", raw_dir=str(tmp_path), stdout=open(tmp_path / "o.txt", "w"))


def test_new_country_spelling_goes_to_issue_then_a_rule_resolves_it(tmp_path):
    write_orders_book(tmp_path, [["05/01/2025", "A", "a@example.com", "", "", "Oostenrijk", "Yearly subscription", 149, "2025-0001", None]])
    run_orders(tmp_path)
    order = Order.objects.get()
    assert order.country == ""  # unknown spelling: not guessed
    issue = ImportIssue.objects.get(field="country")
    assert issue.raw_value == "Oostenrijk" and issue.severity == "error"

    MappingRule.objects.create(field="country", raw_value="  OOSTENRIJK ", target_value="AT", notes="added by staff")
    assert MappingRule.objects.get(field="country", raw_value="oostenrijk").target_value == "AT"  # normalised on save
    run_orders(tmp_path)  # same file, next run: no deploy needed
    order = Order.objects.get()
    assert order.country == "AT" and order.vat_amount == Decimal("31.29")  # Austrian private person pays 21%
    assert not ImportIssue.objects.filter(field="country").exists()


def test_rules_are_cached_for_one_run_but_not_across_runs():
    from apps.imports.common import lookup, rule_cache
    assert lookup("country", "Belgie") == "BE"
    with rule_cache():
        MappingRule.objects.create(field="country", raw_value="Zuid-Afrika", target_value="ZA")
        assert lookup("country", "zuid-afrika") is None  # loaded at the start of the run
    assert lookup("country", "zuid-afrika") == "ZA"  # next run sees it


def test_seeded_rules_cover_countries_products_levels_months_and_colours():
    fields = {f: MappingRule.objects.filter(field=f).count() for f in ("country", "product", "level", "month", "fill_colour")}
    assert all(n > 0 for n in fields.values()), fields
    assert MappingRule.objects.get(field="fill_colour", raw_value="0092d050").target_value == "paid"
    assert MappingRule.objects.get(field="fill_colour", raw_value="none").target_value == "open"
    assert parse_date("12 mrt", 2026) == date(2026, 3, 12) and parse_date("3 sep", 2026) == date(2026, 9, 3)


def test_discount_in_remark_is_found_through_the_discount_table(tmp_path):
    from apps.orders.models import Discount
    Discount.objects.create(code="welcome10", percentage=Decimal("10"), aliases="welkomstkorting")
    write_orders_book(tmp_path, [
        ["05/01/2025", "A", "a@example.com", "", "", "BE", "Yearly subscription", 149, "2025-0001", "black friday!!"],
        ["06/01/2025", "B", "b@example.com", "", "", "BE", "Yearly subscription", 149, "2025-0002", "Welkomstkorting gevraagd"],
        ["07/01/2025", "C", "c@example.com", "", "", "BE", "Yearly subscription", 149, "2025-0003", "nothing special"],
        ["08/01/2025", "D", "d@example.com", "", "", "BE", "Yearly subscription", 149, "2025-0004", "abf-ish text"],  # 'bf' inside a word is not a code
    ])
    run_orders(tmp_path)
    # Imports now set discount_code_claimed (not discount_code); discount_code stays blank for imports.
    codes = dict(Order.objects.values_list("customer__email", "discount_code_claimed"))
    assert codes == {"a@example.com": "BLACKFRIDAY", "b@example.com": "WELCOME10", "c@example.com": "", "d@example.com": ""}
    # All claimed orders get claimed_unverified status; discount_amount stays null until invoice cross-check.
    statuses = dict(Order.objects.values_list("customer__email", "discount_status"))
    assert statuses["a@example.com"] == "claimed_unverified"
    assert statuses["b@example.com"] == "claimed_unverified"
    assert statuses["c@example.com"] == "none"
    assert Order.objects.filter(customer__email="a@example.com").first().discount_amount is None


# ------------------------------------------------------------------ 6b columns by header name

from django.core.management.base import CommandError  # noqa: E402

from apps.imports.columns import MissingColumnsError, resolve_columns  # noqa: E402


def test_columns_are_found_by_name_not_position():
    header = ["Remark", "Prijs", "Order date", "E-mail", "Land", "Product", "extra column nobody asked for"]
    cols = resolve_columns("orders", header, "test file")
    assert (cols["date"], cols["email"], cols["country"], cols["price_excl"], cols["remark"]) == (2, 3, 4, 1, 0)
    assert cols["invoice_nr"] is None and cols["name"] is None  # optional columns may be absent


def test_missing_required_column_is_reported_clearly():
    with pytest.raises(MissingColumnsError) as exc:
        resolve_columns("orders", ["date", "name", "country", "product"], "orders 2026.xlsx, sheet 'orders'")
    msg = str(exc.value)
    assert "orders 2026.xlsx" in msg and "'email'" in msg and "'price_excl'" in msg
    assert "accepted headers: email, mail" in msg and "Headers found: 'date', 'name', 'country', 'product'" in msg
    assert "'country'" not in msg.split("Headers found")[0]  # only the really missing columns are listed


def test_renamed_and_reordered_headers_still_import(tmp_path):
    write_orders_book(
        tmp_path,
        [["Fix this", "05/01/2025", "A", "a@example.com", "Belgie", "Yearly subscription", "€ 149"]],
        header=["Opmerking", "Besteldatum", "Klant", "E-mail", "Land", "Product", "Prijs excl BTW"],
    )
    run_orders(tmp_path)
    o = Order.objects.get()
    assert (o.customer.email, o.country, o.price_excl, o.remark, o.order_date) == ("a@example.com", "BE", Decimal("149.00"), "Fix this", date(2025, 1, 5))
    assert o.customer.name == "A"


def test_import_stops_with_a_clear_message_when_a_required_column_is_gone(tmp_path):
    write_orders_book(tmp_path, [["05/01/2025", "A", "Belgie", "Yearly subscription", 149]], header=["date", "name", "country", "product", "price_excl"])
    with pytest.raises(CommandError, match=r"required column 'email' not found"):
        run_orders(tmp_path)
    assert Order.objects.count() == 0  # nothing half-imported


def test_invoice_register_and_bank_and_others_accept_aliases(tmp_path, settings):
    # invoices: renamed headers on both sheets
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "2026"
    ws.append(["Factuurnummer", "Factuurdatum", "Klant", "Bedrag excl BTW", "BTW", "Totaal", "Opmerking"])
    ws.append(["2026-0001", "05/01/2026", "A", "100,00", "21,00", "121,00", None])
    mo = wb.create_sheet("monthly")
    mo.append(["Invoice number", "Invoice date", "Customer", "E-mail", "Net", "VAT amount", "Gross"])
    mo.append(["M26-01-001", datetime(2026, 1, 31), "M", "m@example.com", 15, 3.15, 18.15])
    path = tmp_path / "ADMIN (new)" / "Facturen 2026.xlsx"
    path.parent.mkdir(parents=True)
    wb.save(path)
    call_command("import_invoices", raw_dir=str(tmp_path), stdout=open(tmp_path / "o.txt", "w"))
    assert Invoice.objects.count() == 2 and Invoice.objects.get(number="2026-0001").total == Decimal("121.00")

    # bank: English header names, other order, no balance column
    bank_file = tmp_path / "ADMIN (new)" / "bank" / "KBC export 2026-01-01 to 2026-06-30.csv"
    bank_file.parent.mkdir(parents=True)
    bank_file.write_text("Booking date;Amount;Counterparty name;Message\n05/01/2026;121,00;Alice;2026-0001\n", encoding="utf-8")
    call_command("import_bank", raw_dir=str(tmp_path), stdout=open(tmp_path / "o.txt", "w"))
    p = Payment.objects.get()
    assert (p.amount, p.counterparty_name, p.message, p.booking_date) == (Decimal("121.00"), "Alice", "2026-0001", date(2026, 1, 5))

    # newsletter: Dutch headers
    (tmp_path / "Marketing").mkdir()
    nb = openpyxl.Workbook()
    nb.active.title = "list"
    nb.active.append(["Voornaam", "E-mailadres", "Toegevoegd", "Verzonden"])
    nb.active.append(["Ann", "ann@example.com", datetime(2025, 5, 1), "x"])
    nb.save(tmp_path / "Marketing" / "newsletter list MASTER.xlsx")
    (tmp_path / "Mail exports" / "yasmine-inbox (unsubscribe replies)").mkdir(parents=True)
    call_command("import_newsletter", raw_dir=str(tmp_path), stdout=open(tmp_path / "o.txt", "w"))
    from apps.marketing.models import NewsletterContact
    c = NewsletterContact.objects.get()
    assert (c.email, c.first_name, c.on_send_list) == ("ann@example.com", "Ann", True)


def test_bank_upload_page_reports_the_missing_column(admin_client):
    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.urls import reverse
    bad = SimpleUploadedFile("x.csv", b"Datum;Naam\n05/01/2026;Alice\n")
    resp = admin_client.post(reverse("bank_upload"), {"file": bad}, follow=True)
    assert b"required column" in resp.content and b"amount" in resp.content and Payment.objects.count() == 0
