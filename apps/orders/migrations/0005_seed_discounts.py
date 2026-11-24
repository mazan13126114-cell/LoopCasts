from decimal import Decimal

from django.db import migrations


def seed(apps, schema_editor):
    Discount = apps.get_model("orders", "Discount")
    Discount.objects.get_or_create(
        code="BLACKFRIDAY",
        defaults=dict(
            percentage=Decimal("30.00"), active=True, aliases="black friday, blackfriday, bf",
            notes="ASSUMPTION, TO CONFIRM: 30% comes from order remarks such as 'BF -30%'. In the 2025 orders the code was used "
                  "between 24/11/2025 and 01/12/2025; no official start/end dates are known, so none are set.",
        ),
    )
    Discount.objects.get_or_create(
        code="SUMMER26",
        defaults=dict(
            percentage=Decimal("0.00"), active=False, aliases="summer26",
            notes="ASSUMPTION, TO CONFIRM: the percentage and the dates of SUMMER26 were not given and the code does not appear in the "
                  "order files. It is inactive with 0% on purpose: set the real percentage and dates, then tick 'active'.",
        ),
    )


class Migration(migrations.Migration):
    dependencies = [("orders", "0004_discount")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
