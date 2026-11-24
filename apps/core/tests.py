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
