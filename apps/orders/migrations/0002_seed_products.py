from decimal import Decimal

from django.db import migrations

PRODUCTS = [
    ("monthly", "Monthly subscription", Decimal("15.00"), 1),
    ("yearly", "Yearly subscription", Decimal("149.00"), 1),
    ("team", "Team licence", Decimal("599.00"), 5),
    ("single", "Single course", Decimal("39.00"), 1),
]


def seed(apps, schema_editor):
    Product = apps.get_model("orders", "Product")
    for code, name, price, seats in PRODUCTS:
        Product.objects.update_or_create(code=code, defaults={"name": name, "price_excl": price, "seats": seats})


class Migration(migrations.Migration):
    dependencies = [("orders", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
