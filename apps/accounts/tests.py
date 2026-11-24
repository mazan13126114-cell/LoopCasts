from datetime import date
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.urls import reverse

from apps.accounts.models import Account
from apps.accounts.services import expire_accounts, renewal_candidates
from apps.billing.models import Invoice
from apps.customers.models import Customer
from apps.orders.models import Product

pytestmark = pytest.mark.django_db
TODAY = date(2026, 6, 30)


def make_account(email, end, active=True, code="yearly", **kw):
    c = Customer.objects.get_or_create(email=email)[0]
    return Account.objects.create(customer=c, product=Product.objects.get(code=code), start_date=date(2025, 1, 1), end_date=end, active=active, **kw)


def test_expire_accounts_dry_run_then_real():
    gone = make_account("a@example.com", date(2026, 6, 29))
    ends_today = make_account("b@example.com", date(2026, 6, 30))
    inactive = make_account("c@example.com", date(2026, 1, 1), active=False)
    lifetime = make_account("d@example.com", None, code="single")
    assert expire_accounts(TODAY, dry_run=True) == 1
    gone.refresh_from_db()
    assert gone.active  # dry run changed nothing
    assert expire_accounts(TODAY) == 1
    for acc in (gone, ends_today, inactive, lifetime):
        acc.refresh_from_db()
    assert (gone.active, ends_today.active, inactive.active, lifetime.active) == (False, True, False, True)
    assert expire_accounts(TODAY) == 0  # running again does nothing


def test_expire_command_output_has_counts_only():
    make_account("secret.person@example.com", date(2026, 1, 1))
    out = StringIO()
    call_command("expire_accounts", "--dry-run", "--as-of", "2026-06-30", stdout=out)
    assert out.getvalue().startswith("1 account(s) would be deactivated") and "@" not in out.getvalue()


def test_renewal_candidates_skip_already_renewed():
    make_account("a@example.com", date(2026, 7, 10))               # ends soon, not renewed
    make_account("b@example.com", date(2026, 7, 12))               # ends soon...
    make_account("b@example.com", date(2027, 7, 12))               # ...but already renewed
    make_account("c@example.com", date(2026, 9, 1))                # too far away
    make_account("d@example.com", date(2026, 7, 1), active=False)  # inactive
    emails = [a.customer.email for a in renewal_candidates(TODAY, 30)]
    assert emails == ["a@example.com"]


def test_renewal_list_command_dry_run_and_csv(settings, tmp_path):
    settings.REPORTS_DIR = tmp_path
    make_account("a@example.com", date(2026, 7, 10), code="monthly")
    out = StringIO()
    call_command("renewal_list", "--dry-run", "--as-of", "2026-06-30", stdout=out)
    assert "DRY RUN: 1 renewal" in out.getvalue() and not (tmp_path / "renewal_list.csv").exists()
    call_command("renewal_list", "--as-of", "2026-06-30", stdout=out)
    text = (tmp_path / "renewal_list.csv").read_text(encoding="utf-8")
    assert "a@example.com" in text and "monthly" in text and "a@example.com" not in out.getvalue()


def login_customer(client, email="cust@example.com"):
    customer = Customer.objects.create(email=email, name="Cust")
    user = get_user_model().objects.create_user(email, email, "Pass-word-12345")
    customer.user = user
    customer.save()
    client.login(username=email, password="Pass-word-12345")
    return customer


def test_customer_area_requires_login(client):
    resp = client.get(reverse("customer_home"))
    assert resp.status_code == 302 and "/accounts/login/" in resp.url


def test_customer_sees_own_subscription_and_invoices_only(client, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    mine = login_customer(client)
    other = Customer.objects.create(email="other@example.com")
    Account.objects.create(customer=mine, product=Product.objects.get(code="yearly"), start_date=date(2026, 1, 1), end_date=date(2099, 1, 1), active=True)
    Account.objects.create(customer=other, product=Product.objects.get(code="team"), start_date=date(2026, 1, 1), end_date=date(2099, 1, 1), active=True)
    mine_inv = Invoice.objects.create(number="2026-0001", customer=mine, issue_date=date(2026, 1, 1), amount_excl=1, vat=0, total=1)
    other_inv = Invoice.objects.create(number="2026-0002", customer=other, issue_date=date(2026, 1, 1), amount_excl=1, vat=0, total=1)
    mine_inv.pdf.save("a.pdf", ContentFile(b"%PDF-1 mine"))
    other_inv.pdf.save("b.pdf", ContentFile(b"%PDF-1 other"))

    page = client.get(reverse("customer_home"))
    assert page.status_code == 200
    body = page.content.decode()
    assert "Yearly subscription" in body and "2026-0001" in body
    assert "Team licence" not in body and "2026-0002" not in body
    assert client.get(reverse("invoice_pdf", args=[mine_inv.pk])).status_code == 200
    assert client.get(reverse("invoice_pdf", args=[other_inv.pk])).status_code == 404


def test_login_logout_flow(client):
    login_customer(client)
    client.logout()
    resp = client.post(reverse("login"), {"username": "cust@example.com", "password": "Pass-word-12345"})
    assert resp.status_code == 302 and resp.url == reverse("customer_home")
    resp = client.post(reverse("logout"))
    assert resp.status_code == 302
    assert client.get(reverse("customer_home")).status_code == 302
