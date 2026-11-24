from django.db import models
from django.db.models import Q


class Product(models.Model):
    CODE_CHOICES = [("monthly", "Monthly"), ("yearly", "Yearly"), ("team", "Team licence"), ("single", "Single course")]

    code = models.CharField(max_length=20, unique=True, choices=CODE_CHOICES)
    name = models.CharField(max_length=100)
    price_excl = models.DecimalField(max_digits=8, decimal_places=2)
    seats = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["price_excl"]

    def __str__(self):
        return self.name


class Order(models.Model):
    STATUS_CHOICES = [("pending", "Pending"), ("invoiced", "Invoiced"), ("paid", "Paid"), ("cancelled", "Cancelled")]
    SOURCE_CHOICES = [("import", "Import"), ("web", "Web")]

    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="orders")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="orders")
    course = models.ForeignKey("courses.Course", null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    order_date = models.DateField()
    country = models.CharField(max_length=2, blank=True)
    price_excl = models.DecimalField(max_digits=10, decimal_places=2)
    discount_code = models.CharField(max_length=50, blank=True)
    vat_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    vat_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=10, decimal_places=2)
    reverse_charge = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="pending")
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default="web")
    remark = models.TextField(blank=True)
    invoice_nr = models.CharField(max_length=20, blank=True, db_index=True, help_text="Invoice number written in the old order file.")
    legacy_reference = models.CharField(max_length=100, blank=True, help_text="Key from the old files, used for idempotent imports.")

    class Meta:
        ordering = ["-order_date", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["legacy_reference"], condition=~Q(legacy_reference=""), name="uniq_order_legacy_reference"
            ),
        ]

    def __str__(self):
        return f"Order {self.pk} ({self.order_date})"
