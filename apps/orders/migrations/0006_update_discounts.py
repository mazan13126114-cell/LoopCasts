"""Step 7a: update SUMMER26 and BLACKFRIDAY with confirmed data, add Student discount."""
from datetime import date
from decimal import Decimal

from django.db import migrations


def update_discounts(apps, schema_editor):
    Discount = apps.get_model("orders", "Discount")
    Product = apps.get_model("orders", "Product")

    # BLACKFRIDAY: observed dates from order file, all 4 products, more aliases
    bf, _ = Discount.objects.get_or_create(code="BLACKFRIDAY", defaults={"percentage": Decimal("30.00"), "active": True})
    bf.percentage = Decimal("30.00")
    bf.valid_from = date(2025, 11, 24)
    bf.valid_to = date(2025, 12, 1)
    bf.active = True
    bf.aliases = "BF, black friday, blackfriday"
    bf.notes = (
        "30% seen in order remarks (BF -30%), official dates unconfirmed. "
        "Observed window: 2025-11-24 to 2025-12-01. Valid for all four products."
    )
    bf.save()
    # Apply to all 4 products (clear first to avoid duplicates on re-run)
    bf.products.set(Product.objects.all())

    # SUMMER26: 20%, yearly only, confirmed from newsletter 2026-06-25
    summer, _ = Discount.objects.get_or_create(code="SUMMER26", defaults={"percentage": Decimal("20.00"), "active": True})
    summer.percentage = Decimal("20.00")
    summer.valid_from = date(2026, 6, 25)
    summer.valid_to = date(2026, 7, 15)
    summer.active = True
    summer.aliases = "summer26"
    summer.notes = "20% from newsletter 2026-06-25. Yearly subscription only."
    summer.save()
    yearly = Product.objects.filter(code="yearly").first()
    if yearly:
        summer.products.set([yearly])

    # STUDENT: open policy question, inactive, no percentage yet
    student, _ = Discount.objects.get_or_create(code="STUDENT", defaults={"percentage": Decimal("0.00"), "active": False})
    student.percentage = Decimal("0.00")
    student.active = False
    student.aliases = "student"
    student.notes = (
        "OPEN POLICY QUESTION: about 10 orders say 'student, discount? ask M.' "
        "No percentage confirmed. Inactive until policy is decided."
    )
    student.save()


class Migration(migrations.Migration):
    dependencies = [("orders", "0005_seed_discounts")]
    operations = [migrations.RunPython(update_discounts, migrations.RunPython.noop)]
