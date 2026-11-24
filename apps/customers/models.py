from django.conf import settings
from django.db import models


class Customer(models.Model):
    email = models.EmailField(unique=True, help_text="Always stored in lowercase.")
    name = models.CharField(max_length=200, blank=True)
    company = models.CharField(max_length=200, blank=True)
    vat_number = models.CharField(max_length=32, blank=True)
    country = models.CharField(max_length=2, blank=True, help_text="ISO 3166-1 alpha-2 code, e.g. BE")
    address = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="customer")

    class Meta:
        ordering = ["email"]

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        self.country = (self.country or "").strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.company or self.name or self.email
