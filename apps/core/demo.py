"""Fake (anonymised) data with the same shapes and volumes as the real company data.

Everything here is invented: names come from short word lists, e-mail addresses end in example.com/.org/.net (reserved
domains that never reach a real person), bank accounts are obviously fake. The random generator is seeded, so the same
data is produced every time.
"""
import calendar
import csv
import random
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction

from apps.accounts.models import Account
from apps.billing.models import Invoice, InvoiceCounter, Payment
from apps.billing.reference import reference_for_invoice
from apps.billing.vat import calculate_vat
from apps.courses.models import Course, Video
from apps.customers.models import Customer
from apps.imports.models import ImportIssue, ImportRun
from apps.marketing.models import NewsletterContact
from apps.orders.models import Order, Product

FAKE_DOMAINS = ("example.com", "example.org", "example.net")
FIRST = ("Anna Bram Chloe Daan Emma Finn Giel Hanne Ilse Jens Kato Lars Mila Noor Owen Pien Quinn Robbe Sara Tess Uma Viktor "
         "Wout Xena Yara Zeno Alix Bo Cas Dries Elke Fien Gust Hugo Iris Jules Kobe Lien Maud Nand Oona Pim Rune Stan Tibe "
         "Uli Vera Wim Yenthe").split()
LAST = ("Aerts Bosman Claes Dewit Evers Fabry Geerts Hendrix Imbrechts Jacobs Kuipers Lambert Maes Nys Observ Peeters Quirijns "
        "Rutten Smets Thys Uyttersprot Verbeke Willems Xhonneux Yperman Zegers Vermeulen Janssen Mertens Goossens Wouters "
        "Dubois Martens Hermans Segers Michiels Pauwels Lemmens Cools").split()
COMPANY_SUFFIX = ("BV", "NV", "Consulting", "Analytics", "Labs", "Studio", "Group", "Solutions")
TOPICS = ("Automation basics|Webhooks|Cron and schedulers|Shell scripting|Prompt engineering|AI agents|REST APIs|GitHub Actions|"
          "Data pipelines|Spreadsheet automation|Email workflows|Docker for analysts|SQL for automation|Python scripting|"
          "Error handling|Monitoring|Document parsing|Chatbots|Retrieval search|Scheduling jobs|Testing workflows|"
          "Secrets and keys|Dashboards|Web scraping|Notifications|Forms and surveys|Payments basics|CRM syncing|"
          "Reporting|Version control").split()
NON_EU = ["US", "GB", "CH", "CA"]
EU_OTHER = ["NL", "FR", "DE", "IT", "ES", "LU", "IE", "PL"]


class DemoBuilder:
    def __init__(self, seed=2026):
        self.rng = random.Random(seed)
        self.used_emails = set()
        self.products = {p.code: p for p in Product.objects.all()}

    # ----------------------------------------------------------- helpers
    def email(self, first, last):
        while True:
            e = f"{first}.{last}{self.rng.randint(1, 9999)}@{self.rng.choice(FAKE_DOMAINS)}".lower()
            if e not in self.used_emails:
                self.used_emails.add(e)
                return e

    def person(self):
        return self.rng.choice(FIRST), self.rng.choice(LAST)

    def rand_date(self, start, end):
        return start + timedelta(days=self.rng.randint(0, (end - start).days))

    def iban(self):
        return "BE00" + "".join(str(self.rng.randint(0, 9)) for _ in range(12))

    def vat_number(self, country):
        digits = "".join(str(self.rng.randint(0, 9)) for _ in range(9))
        return {"BE": "BE0" + digits, "NL": "NL" + digits + "B01", "FR": "FR12" + digits, "DE": "DE" + digits}.get(country, country + digits)

    # ----------------------------------------------------------- reset / verify
    @staticmethod
    def wipe():
        for model in (Payment, Invoice, Order, Account, Video, NewsletterContact, ImportIssue, ImportRun, InvoiceCounter, Customer):
            model.objects.all().delete()
        # Only wipe demo placeholder courses (slug starts with demo-course-); imported real courses survive a reset.
        Course.objects.filter(slug__startswith="demo-course-").delete()
        get_user_model().objects.filter(is_staff=False, is_superuser=False).delete()

    @staticmethod
    def verify():
        """Return a list of problems; empty means the database contains only fake data."""
        problems = []
        suffixes = tuple("@" + d for d in FAKE_DOMAINS)
        for label, qs in (("customer", Customer.objects.values_list("email", flat=True)),
                          ("newsletter contact", NewsletterContact.objects.values_list("email", flat=True))):
            bad = sum(1 for e in qs if not e.endswith(suffixes))
            if bad:
                problems.append(f"{bad} {label}(s) with a non-demo e-mail address")
        bad_users = sum(1 for e in get_user_model().objects.filter(is_staff=False).values_list("email", flat=True) if e and not e.endswith(suffixes))
        if bad_users:
            problems.append(f"{bad_users} login user(s) with a non-demo e-mail address")
        bad_pay = Payment.objects.exclude(counterparty_account__startswith="BE00").count()
        if bad_pay:
            problems.append(f"{bad_pay} payment(s) with a counterparty account that is not a demo account")
        return problems

    # ----------------------------------------------------------- build
    @transaction.atomic
    def build(self):
        stats = {}
        customers = self.make_customers(1941)
        stats["customers"] = len(customers)
        courses = self.make_courses()
        stats["courses"] = len(courses)
        stats["videos"] = self.make_videos(courses)
        orders25, orders26 = self.make_orders(customers, courses)
        stats["orders"] = len(orders25) + len(orders26)
        inv26 = self.make_invoices_2026(orders26)
        monthly = self.make_monthly_invoices(customers)
        stats["invoices"] = len(inv26) + len(monthly)
        stats["payments"] = self.make_payments(inv26, monthly)
        stats["accounts"] = self.make_accounts(customers)
        stats["newsletter_contacts"] = self.make_newsletter(customers)
        stats["demo_upload_csv_rows"] = None
        return stats

    def make_customers(self, n):
        objs = []
        for _ in range(n):
            first, last = self.person()
            country = self.rng.choices(["BE"] + EU_OTHER + NON_EU, weights=[55, 15, 6, 6, 3, 3, 2, 2, 2, 3, 2, 1, 1], k=1)[0]
            company = self.rng.random() < 0.2
            vat_no = self.vat_number(country) if company and self.rng.random() < 0.7 else ""
            objs.append(Customer(
                email=self.email(first, last), name=f"{first} {last}", company=f"{last} {self.rng.choice(COMPANY_SUFFIX)}" if company else "",
                vat_number=vat_no, country=country, address=f"Demo street {self.rng.randint(1, 99)}, {self.rng.randint(1000, 9999)} Demo City",
            ))
        Customer.objects.bulk_create(objs)
        return list(Customer.objects.order_by("id"))

    def make_courses(self):
        titles = [f"{t} {s}" for s in ("fundamentals", "in practice") for t in TOPICS]
        statuses = ["live"] * 53 + ["retired"] * 4 + ["draft"] * 3
        levels = ["beginner", "intermediate", "advanced"]
        objs = []
        for i, title in enumerate(titles):
            st = statuses[i]
            objs.append(Course(
                title=title, slug=f"demo-course-{i + 1}", level=levels[i % 3], status=st, video_count=0,
                duration_minutes=self.rng.randint(30, 240), published=self.rand_date(date(2023, 1, 1), date(2026, 5, 31)),
                single_price=Decimal("39.00") if st == "live" and i % 5 else None,
            ))
        Course.objects.bulk_create(objs)
        return list(Course.objects.order_by("id"))

    def make_videos(self, courses):
        with_videos = courses[:-1]  # the last (draft) course has no Vimeo folder, like in the real catalogue
        counts = [10] * 59
        for i in range(599 - 590):
            counts[i] += 1
        ids, objs = set(), []
        for course, cnt in zip(with_videos, counts):
            for k in range(cnt):
                while True:
                    vid = str(self.rng.randint(100000000, 999999999))
                    if vid not in ids:
                        ids.add(vid)
                        break
                objs.append(Video(
                    vimeo_id=vid, title=f"{course.title} - lesson {k + 1}", course=course, duration_seconds=self.rng.randint(120, 1500),
                    privacy="disable", has_description=self.rng.random() < 0.77, has_chapters=self.rng.random() < 0.6, has_captions=False,
                    uploaded=self.rand_date(date(2023, 1, 1), date(2026, 6, 1)),
                ))
        for v in self.rng.sample(objs, 3):
            v.privacy = "anybody"
        Video.objects.bulk_create(objs)
        for course, cnt in zip(with_videos, counts):
            Course.objects.filter(pk=course.pk).update(video_count=cnt)
        return len(objs)

    def vat_for(self, customer, price):
        return calculate_vat(price, customer.country, customer.vat_number, is_company=bool(customer.company))

    def make_orders(self, customers, courses):
        buyers = customers[:910]
        live = [c for c in courses if c.status == "live"]
        codes = ["yearly"] * 56 + ["single"] * 18 + ["monthly"] * 14 + ["team"] * 12

        def new_order(date_, number, status):
            cust = self.rng.choice(buyers)
            code = self.rng.choice(codes)
            product = self.products[code]
            vat = self.vat_for(cust, product.price_excl)
            return Order(
                customer=cust, product=product, course=self.rng.choice(live) if code == "single" else None, order_date=date_,
                country=cust.country, price_excl=vat.price_excl, vat_rate=vat.vat_rate, vat_amount=vat.vat_amount, total=vat.total,
                reverse_charge=vat.reverse_charge, status=status, source="import", invoice_nr=number,
            )

        d25 = sorted(self.rand_date(date(2025, 1, 1), date(2025, 12, 31)) for _ in range(707))
        o25 = [new_order(d, f"2025-{i + 1:04d}", "paid") for i, d in enumerate(d25)]
        d26 = sorted(self.rand_date(date(2026, 1, 2), date(2026, 6, 28)) for _ in range(300))
        numbers = [n for n in range(1, 284) if n not in (23, 88, 241)]  # 280 numbers: gaps like the real register
        o26 = []
        for i, d in enumerate(d26):
            number = f"2026-{numbers[i]:04d}" if i < 280 else ""
            o26.append(new_order(d, number, "invoiced" if number else "pending"))
        Order.objects.bulk_create(o25 + o26)
        all_orders = list(Order.objects.order_by("id"))
        for i, o in enumerate(all_orders):
            o.legacy_reference = f"demo{'2025' if i < 707 else '2026'}:{i + 2}"
        Order.objects.bulk_update(all_orders, ["legacy_reference"])
        return all_orders[:707], all_orders[707:]

    def make_invoices_2026(self, orders26):
        numbered = [o for o in orders26 if o.invoice_nr]
        statuses = ["paid"] * 206 + ["paid_wrong_amount"] * 6 + ["open"] * 70
        # Open invoices are mostly the recent ones.
        recent = list(range(len(numbered) + 2 - 120, len(numbered) + 2))
        open_slots = set(self.rng.sample(recent, 60)) | set(self.rng.sample(range(0, len(numbered) + 2 - 120), 10))
        rows = []  # (order or None, number, issue_date, customer, excl, vat, total)
        for o in numbered:
            rows.append((o, o.invoice_nr, o.order_date, o.customer, o.price_excl, o.vat_amount, o.total))
            if o.invoice_nr in ("2026-0029", "2026-0071"):  # the real register has these two numbers twice
                rows.append((None, o.invoice_nr, o.order_date, o.customer, o.price_excl, o.vat_amount, o.total))
        status_for = {}
        non_open = [i for i in range(len(rows)) if i not in open_slots]
        orange = set(self.rng.sample(non_open, 6))
        for i in range(len(rows)):
            status_for[i] = "open" if i in open_slots else ("paid_wrong_amount" if i in orange else "paid")
        # exact volumes as in the real register: 206 paid, 6 orange, 70 open
        invoices = []
        for i, (o, number, d, cust, excl, vat, total) in enumerate(rows):
            st = status_for[i]
            invoices.append(Invoice(
                number=number, order=o, customer=cust, customer_name_snapshot=cust.company or cust.name, issue_date=d, amount_excl=excl, vat=vat,
                total=total, status=st, paid_date=(d + timedelta(days=self.rng.randint(1, 20))) if st != "open" else None,
                legacy_sheet="2026", legacy_reference=f"2026:{i + 2}", legacy_colour={"paid": "0092D050", "paid_wrong_amount": "00FFC000"}.get(st, ""),
            ))
        Invoice.objects.bulk_create(invoices)
        paid_orders = [i.order for i in invoices if i.order and i.status != "open"]
        for o in paid_orders:
            o.status = "paid"
        Order.objects.bulk_update(paid_orders, ["status"])
        InvoiceCounter.objects.update_or_create(year=2026, defaults={"last_number": 283})
        return list(Invoice.objects.filter(legacy_sheet="2026"))

    def make_monthly_invoices(self, customers):
        subs = customers[1000:1212]  # 212 monthly customers
        no_vat = set(c.pk for c in subs[:11])  # 11 customers x 6 months = 66 invoices without VAT
        rows = []
        for month in range(1, 7):
            last_day = date(2026, month, calendar.monthrange(2026, month)[1])
            for k, c in enumerate(subs, start=1):
                rows.append((f"M26-{month:02d}-{k:03d}", last_day, c, Decimal("15.00"), Decimal("0.00") if c.pk in no_vat else Decimal("3.15")))
        open_idx = set(range(len(rows) - 167, len(rows)))
        invoices = [
            Invoice(number=n, customer=c, customer_name_snapshot=c.name, issue_date=d, amount_excl=Decimal("15.00"), vat=v, total=Decimal("15.00") + v,
                    status="open" if i in open_idx else "paid", paid_date=None if i in open_idx else d + timedelta(days=3),
                    legacy_sheet="monthly", legacy_reference=f"monthly:{i + 2}")
            for i, (n, d, c, _, v) in enumerate(rows)
        ]
        Invoice.objects.bulk_create(invoices)
        return list(Invoice.objects.filter(legacy_sheet="monthly"))

    def make_payments(self, inv26, monthly):
        objs = []
        fillers = ["Thank you", "Payment", "Course", "Subscription", "Betaling", "Merci"]

        def pay(d, amount, name, message):
            objs.append(Payment(booking_date=d, amount=amount, counterparty_name=name, counterparty_account=self.iban(), message=message,
                                imported_from="demo", line_hash=f"demo-{len(objs)}"))

        paid26 = [i for i in inv26 if i.status != "open"]
        with_number = 0
        for k, inv in enumerate(paid26):  # 61 messages carry an invoice number (like the real bank file), 20 the structured reference
            d = inv.paid_date or inv.issue_date
            amount = inv.amount_excl if inv.status == "paid_wrong_amount" else inv.total
            if k % 3 == 0 and with_number < 61:
                msg, with_number = inv.number, with_number + 1
            elif k % 3 == 1 and k < 60:
                msg = reference_for_invoice(inv.number)
            else:
                msg = self.rng.choice(fillers)
            pay(d, amount, inv.customer_name_snapshot, msg)
        for inv in monthly:
            if inv.status == "paid":
                r = self.rng.random()
                msg = inv.number if r < 0.19 else ("" if r < 0.27 else self.rng.choice(fillers))
                pay(inv.paid_date, inv.total, inv.customer_name_snapshot, msg)
        while len(objs) < 1450:  # payments that match nothing (no message)
            first, last = self.person()
            pay(self.rand_date(date(2026, 1, 2), date(2026, 6, 29)),
                Decimal(str(self.rng.choice([15, 39, 149, 599, 18.15, 47.19, 180.29]))).quantize(Decimal("0.01")), f"{first} {last}", "")
        objs = objs[:1450]
        Payment.objects.bulk_create(objs)
        return len(objs)

    def make_accounts(self, customers):
        end_cut = date(2026, 6, 30)
        states = (["expired"] * 123 + ["soon"] * 53 + ["nodate"] * 507 + ["future"] * 555 + ["inactive"] * 723)
        self.rng.shuffle(states)
        owners = customers + customers[:20]  # 20 people have two accounts (repeated e-mail)
        objs = []
        for i, (cust, st) in enumerate(zip(owners, states)):
            product = self.products["single" if st == "nodate" else self.rng.choice(["yearly", "yearly", "monthly", "team"])]
            if st == "expired":
                end = self.rand_date(date(2025, 11, 1), date(2026, 6, 29))
            elif st == "soon":
                end = self.rand_date(end_cut, end_cut + timedelta(days=30))
            elif st == "nodate":
                end = None
            elif st == "future":
                end = self.rand_date(end_cut + timedelta(days=31), date(2027, 6, 30))
            else:
                end = self.rand_date(date(2024, 6, 1), date(2026, 3, 31))
            start = (end - timedelta(days=365)) if end else self.rand_date(date(2024, 1, 1), date(2026, 5, 31))
            objs.append(Account(customer=cust, product=product, start_date=start, end_date=end, active=st != "inactive", seats_used=1,
                                legacy_user_id=i + 1, must_reset_password=True))
        Account.objects.bulk_create(objs)
        User = get_user_model()
        users = []
        for c in customers:
            u = User(username=c.email, email=c.email)
            u.set_unusable_password()
            users.append(u)
        User.objects.bulk_create(users)
        by_name = {u.username: u for u in User.objects.filter(username__in=[c.email for c in customers])}
        for c in customers:
            c.user = by_name[c.email]
        Customer.objects.bulk_update(customers, ["user"])
        return len(objs)

    def make_newsletter(self, customers):
        objs, emails = [], set()
        for c in customers[:874]:
            emails.add(c.email)
            objs.append(NewsletterContact(email=c.email, first_name=c.name.split()[0], is_customer=True))
        while len(objs) < 5935:
            first, last = self.person()
            e = self.email(first, last)
            emails.add(e)
            objs.append(NewsletterContact(email=e, first_name=first))
        for o in objs:
            o.source = "master list"
            o.added = self.rand_date(date(2023, 1, 1), date(2026, 6, 1)) if self.rng.random() < 0.65 else None
            o.on_send_list = self.rng.random() < 0.47
        on_list = self.rng.sample(objs, 16)
        for k, o in enumerate(on_list):  # 16 people who unsubscribed are still on the list, 7 of them still receive the newsletter
            o.consent_status, o.unsubscribed_at, o.on_send_list = "unsubscribed", self.rand_date(date(2026, 1, 1), date(2026, 6, 20)), k < 7
        extra = []
        for _ in range(29):
            first, last = self.person()
            extra.append(NewsletterContact(email=self.email(first, last), first_name=first, source="unsubscribe reply", consent_status="unsubscribed",
                                           unsubscribed_at=self.rand_date(date(2026, 1, 1), date(2026, 6, 20))))
        NewsletterContact.objects.bulk_create(objs + extra)
        return len(objs) + len(extra)

    def write_demo_upload_csv(self, path):
        """A small fake KBC export that exercises the review page: matched, uncertain, wrong amount and unmatched."""
        open_inv = list(Invoice.objects.filter(status="open", legacy_sheet="2026").order_by("-issue_date")[:14])
        rows = []
        today = date(2026, 7, 1)

        def add(d, amount, name, msg):
            rows.append([self.iban(), d.strftime("%d/%m/%Y"), f"{amount:.2f}".replace(".", ","), "EUR", name, self.iban(), msg, "1000,00"])

        for inv in open_inv[:4]:
            add(today, inv.total, "Someone Else", reference_for_invoice(inv.number))          # matched by reference
        for inv in open_inv[4:7]:
            add(today, inv.total, inv.customer_name_snapshot.upper(), "")                      # matched by amount and name
        for inv in open_inv[7:9]:
            add(today, inv.total, inv.customer.name.split()[0][0] + ". " + inv.customer.name.split()[-1], "")  # uncertain: only an initial and the surname
        for inv in open_inv[9:11]:
            add(today, inv.amount_excl, inv.customer_name_snapshot, inv.number)               # price without VAT -> wrong amount
        add(today, Decimal("12.34"), "Nobody Known", "hello")                                  # unmatched
        add(today, Decimal("77.00"), "Unknown Person", "")                                     # unmatched
        rows.append([self.iban(), today.strftime("%d/%m/%Y"), "-250,00", "EUR", "Demo Landlord", self.iban(), "rent", "1000,00"])  # outgoing
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(["Rekeningnummer", "Datum", "Bedrag", "Munt", "Naam tegenpartij", "Rekening tegenpartij", "Vrije mededeling", "Saldo"])
            w.writerows(rows)
        return len(rows)
