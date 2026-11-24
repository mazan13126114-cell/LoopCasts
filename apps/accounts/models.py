from django.db import models


class Account(models.Model):
    """A member account on the website (what the customer gets after paying)."""

    customer = models.ForeignKey("customers.Customer", on_delete=models.CASCADE, related_name="accounts")
    product = models.ForeignKey("orders.Product", null=True, blank=True, on_delete=models.SET_NULL, related_name="accounts")
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    active = models.BooleanField(default=False)
    seats_used = models.PositiveIntegerField(default=1)
    legacy_user_id = models.PositiveIntegerField(null=True, blank=True, unique=True)
    must_reset_password = models.BooleanField(default=True)

    class Meta:
        ordering = ["-end_date", "-id"]

    def __str__(self):
        return f"Account {self.pk} ({'active' if self.active else 'inactive'})"
