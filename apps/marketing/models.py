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


class NewsletterReply(models.Model):
    """A reply to the newsletter, read by n8n from the reply mailbox and classified by Django."""

    ACTION_CHOICES = [("unsubscribed", "Unsubscribed"), ("ignored", "Ignored (auto-reply or bounce)"), ("review", "Needs review")]

    message_id = models.CharField(max_length=300, unique=True, help_text="E-mail Message-ID, so a reply is handled once.")
    sender = models.EmailField()
    subject = models.CharField(max_length=300, blank=True)
    snippet = models.TextField(blank=True, help_text="Start of the message, kept only for replies that need review.")
    received_at = models.DateTimeField(null=True, blank=True)
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    resolved = models.BooleanField(default=False, help_text="Tick when a person has handled a reply that needed review.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        verbose_name_plural = "newsletter replies"

    def __str__(self):
        return f"{self.get_action_display()}: {self.subject[:40]}"
