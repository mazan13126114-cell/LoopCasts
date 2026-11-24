from django.conf import settings


def test_timezone_is_brussels():
    assert settings.TIME_ZONE == "Europe/Brussels"


def test_raw_data_dir_is_private():
    assert settings.RAW_DATA_DIR.parts[-2:] == ("data", "raw")


# ------------------------------------------------------------------ 4f demo data

from io import StringIO  # noqa: E402

import pytest  # noqa: E402
from django.core.management import CommandError, call_command  # noqa: E402
from django.db.models import Count  # noqa: E402

from apps.accounts.models import Account  # noqa: E402
from apps.billing.models import Invoice, Payment  # noqa: E402
from apps.courses.models import Course, Video  # noqa: E402
from apps.customers.models import Customer  # noqa: E402
from apps.marketing.models import NewsletterContact  # noqa: E402
from apps.orders.models import Order  # noqa: E402


@pytest.mark.django_db
def test_demo_data_volumes_shapes_and_safety(settings, tmp_path):
    settings.BASE_DIR = tmp_path  # the fake bank CSV is written below BASE_DIR/data/demo
    out = StringIO()
    call_command("demo_data", stdout=out)
    assert (Customer.objects.count(), Order.objects.count(), Payment.objects.count(), Account.objects.count()) == (1941, 1007, 1450, 1961)
    assert (Course.objects.count(), Video.objects.count(), NewsletterContact.objects.count()) == (60, 599, 5964)
    assert Invoice.objects.count() == 1554
    assert dict(Invoice.objects.filter(legacy_sheet="2026").values_list("status").annotate(n=Count("id"))) == {
        "paid": 206, "paid_wrong_amount": 6, "open": 70}
    assert Video.objects.exclude(privacy="disable").count() == 3 and Video.objects.filter(has_captions=True).count() == 0
    assert (tmp_path / "data" / "demo" / "kbc_demo_upload.csv").exists()

    # every address is a reserved example domain, so nothing can reach a real person
    assert not Customer.objects.exclude(email__regex=r"@example\.(com|org|net)$").exists()
    assert not NewsletterContact.objects.exclude(email__regex=r"@example\.(com|org|net)$").exists()
    call_command("demo_data", "--verify", stdout=out)

    # a second run without --reset is refused, with --reset it gives the same volumes (seeded)
    with pytest.raises(CommandError):
        call_command("demo_data", stdout=out)
    call_command("demo_data", "--reset", stdout=out)
    assert Customer.objects.count() == 1941 and Order.objects.count() == 1007


@pytest.mark.django_db
def test_demo_verify_detects_a_real_looking_address():
    Customer.objects.create(email="someone@gmail.com")
    with pytest.raises(CommandError, match="NOT demo-only"):
        call_command("demo_data", "--verify", stdout=StringIO())


# ------------------------------------------------------------------ 5 deployment readiness

import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

from django.urls import reverse  # noqa: E402


@pytest.mark.django_db
def test_health_endpoint_reports_ok_without_data(client):
    resp = client.get(reverse("health"))
    assert resp.status_code == 200 and resp.json() == {"status": "ok"}


@pytest.mark.django_db
def test_demo_mode_banner_and_import_guard(client, settings):
    settings.DEMO_MODE = True
    page = client.get(reverse("order_form"))
    assert b"Demo with fake data" in page.content
    for name in ("import_all", "import_orders"):
        with pytest.raises(CommandError, match="DEMO_MODE"):
            call_command(name, stdout=StringIO())


# ------------------------------------------------------------------ 7b demo hardening

@pytest.mark.django_db
def test_about_page_renders(client):
    resp = client.get(reverse("about"))
    assert resp.status_code == 200 and b"LoopCasts" in resp.content


@pytest.mark.django_db
def test_demo_data_creates_demo_users(settings, tmp_path):
    import os
    settings.BASE_DIR = tmp_path
    out = StringIO()
    os.environ["DEMO_STAFF_PASSWORD"] = "test-staff-pw"
    try:
        call_command("demo_data", stdout=out)
    finally:
        del os.environ["DEMO_STAFF_PASSWORD"]
    output = out.getvalue()
    assert "staff@example.com" in output
    assert "DEMO_STAFF_PASSWORD" in output  # env-supplied password is not echoed; label is printed instead
    assert "customer@example.com" in output
    from django.contrib.auth import get_user_model
    User = get_user_model()
    assert User.objects.filter(username="staff@example.com", is_staff=True).exists()
    assert User.objects.filter(username="customer@example.com", is_staff=False).exists()


def test_startup_refuses_if_raw_data_dir_exists_in_production(settings, tmp_path):
    """The AppConfig.ready() check rejects boot when data/raw/ exists and DEBUG is false."""
    raw_dir = tmp_path / "data" / "raw"
    raw_dir.mkdir(parents=True)
    settings.BASE_DIR = tmp_path
    settings.DEBUG = False
    from apps.core.apps import CoreConfig
    cfg = CoreConfig("apps.core", __import__("apps.core"))
    with pytest.raises(RuntimeError, match="STARTUP REFUSED"):
        cfg.ready()


def test_production_settings_are_secure():
    """Start a fresh interpreter with DEBUG=false (settings are read at start-up)."""
    code = (
        "import os; os.environ['DJANGO_SETTINGS_MODULE']='config.settings'; os.environ['DEBUG']='false'; os.environ['SECRET_KEY']='x'*60;"
        "os.environ['RENDER_EXTERNAL_HOSTNAME']='demo.onrender.com'; os.environ['DATABASE_URL']='sqlite://:memory:';"
        "from django.conf import settings as s;"
        "assert s.SESSION_COOKIE_SECURE and s.CSRF_COOKIE_SECURE and s.SECURE_SSL_REDIRECT and not s.DEBUG;"
        "assert 'demo.onrender.com' in s.ALLOWED_HOSTS and 'https://demo.onrender.com' in s.CSRF_TRUSTED_ORIGINS;"
        "print('ok')"
    )
    env = {k: v for k, v in os.environ.items() if k not in ("SECRET_KEY", "DEBUG", "DATABASE_URL")}
    ok = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(settings.BASE_DIR), env=env)
    assert ok.stdout.strip() == "ok", ok.stderr
