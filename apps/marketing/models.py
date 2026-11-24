from django.db import models


class NewsletterContact(models.Model):
    CONSENT_CHOICES = [("unknown", "Unknown"), ("consented", "Consented"), ("unsubscribed", "Unsubscribed")]

    email = models.EmailField(unique=True, help_text="Always stored in lowercase.")
    first_name = models.CharField(max_length=100, blank=True)
    added = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=100, blank=True)
    consent_status = models.CharField(max_length=20, choices=CONSENT_CHOICES, default="unknown")
    unsubscribed_at = models.DateField(null=True, blank=True)
    is_customer = models.BooleanField(default=False)
    on_send_list = models.BooleanField(default=False, help_text='The "sent?" column of the master list is filled: this address gets the newsletter.')

    class Meta:
        ordering = ["email"]

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email
