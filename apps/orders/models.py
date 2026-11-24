from datetime import date

from django.core.validators import MaxValueValidator, MinValueValidator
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


class Discount(models.Model):
    """A discount code. All discount handling (order form, imports) reads this table; nothing is hard-coded."""

    code = models.CharField(max_length=50, unique=True, help_text="Stored in capitals, e.g. BLACKFRIDAY.")
    percentage = models.DecimalField(max_digits=5, decimal_places=2, validators=[MinValueValidator(0), MaxValueValidator(100)],
                                     help_text="Percent taken off the price excl. VAT, e.g. 30.00.")
    valid_from = models.DateField(null=True, blank=True, help_text="Empty = no start date.")
    valid_to = models.DateField(null=True, blank=True, help_text="Empty = no end date (inclusive).")
    products = models.ManyToManyField(Product, blank=True, related_name="discounts", help_text="Empty = valid for every product.")
    active = models.BooleanField(default=True)
    aliases = models.CharField(
        max_length=300, blank=True,
        help_text="Other spellings staff typed in order remarks, comma separated (used by the import only), e.g. black friday, bf.",
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["code"]

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.code} ({self.percentage}%)"

    def can_use(self, product, on_date: date):
        """Return (ok, reason) for using this code on `on_date` for `product`."""
        if not self.active:
            return False, "This discount code is not valid."
        if self.valid_from and on_date < self.valid_from:
            return False, f"This discount code is valid from {self.valid_from:%d/%m/%Y}."
        if self.valid_to and on_date > self.valid_to:
            return False, "This discount code has expired."
        if self.pk and self.products.exists() and not self.products.filter(pk=product.pk).exists():
            return False, "This discount code is not valid for the chosen product."
        return True, ""


class Order(models.Model):
    STATUS_CHOICES = [("pending", "Pending"), ("invoiced", "Invoiced"), ("paid", "Paid"), ("cancelled", "Cancelled")]
    SOURCE_CHOICES = [("import", "Import"), ("web", "Web")]

    customer = models.ForeignKey("customers.Customer", on_delete=models.PROTECT, related_name="orders")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="orders")
    course = models.ForeignKey("courses.Course", null=True, blank=True, on_delete=models.SET_NULL, related_name="orders")
    order_date = models.DateField()
    country = models.CharField(max_length=2, blank=True)
    price_excl = models.DecimalField(max_digits=10, decimal_places=2)
    discount_code = models.CharField(max_length=50, blank=True,
                                     help_text="Validated and applied code (web orders). Empty for imports.")
    discount_percentage = models.DecimalField(max_digits=5, decimal_places=2, default=0,
                                              help_text="Percentage applied (web). 0 means no discount.")
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                          help_text="Confirmed saving (list_price - price_excl). Null means unverified.")
    discount_code_claimed = models.CharField(max_length=50, blank=True,
                                             help_text="Code found in the remark of an imported order (not validated).")
    discount_percentage_claimed = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True,
                                                      help_text="Percentage from the remark or the Discount table (import only, not verified).")
    DISCOUNT_STATUS_CHOICES = [
        ("none", "No discount"),
        ("applied_known", "Applied and confirmed"),
        ("claimed_unverified", "Claimed in remark, not yet verified"),
    ]
    discount_status = models.CharField(max_length=20, choices=DISCOUNT_STATUS_CHOICES, default="none")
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
