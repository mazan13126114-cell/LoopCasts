from django.db import models


class Invoice(models.Model):
    STATUS_CHOICES = [
        ("open", "Open"),
        ("paid", "Paid"),
        ("paid_wrong_amount", "Paid (wrong amount)"),
        ("cancelled", "Cancelled"),
    ]

    # Not unique in the database on purpose: the old register has duplicate numbers (reported as ImportIssue).
    # New invoices get numbers from billing.numbering (step 2), which never produces duplicates.
    number = models.CharField(max_length=20, db_index=True)
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="invoices")
    customer = models.ForeignKey("customers.Customer", null=True, blank=True, on_delete=models.SET_NULL, related_name="invoices")
    customer_name_snapshot = models.CharField(max_length=200, blank=True)
    issue_date = models.DateField()
    amount_excl = models.DecimalField(max_digits=10, decimal_places=2)
    vat = models.DecimalField(max_digits=10, decimal_places=2)
    total = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default="open")
    paid_date = models.DateField(null=True, blank=True)
    pdf = models.FileField(upload_to="invoices/", blank=True)
    legacy_colour = models.CharField(max_length=8, blank=True, help_text="Fill colour in the old Excel register (ARGB).")
    legacy_sheet = models.CharField(max_length=20, blank=True)
    legacy_reference = models.CharField(max_length=60, blank=True, help_text="Sheet and row in the old register, for idempotent imports.")
    remark = models.TextField(blank=True)
    checkout_session_id = models.CharField(max_length=80, blank=True, help_text="Last Stripe Checkout session started for this invoice (cs_...).")
    reminders_on_hold = models.BooleanField(
        default=False, help_text="Tick for a dispute or a payment being checked: no automatic reminders are sent.")

    class Meta:
        ordering = ["-issue_date", "-number"]
        constraints = [
            models.UniqueConstraint(
                fields=["legacy_reference"], condition=~models.Q(legacy_reference=""), name="uniq_invoice_legacy_reference"
            ),
        ]

    def __str__(self):
        return self.number


class InvoiceCounter(models.Model):
    """One row per year. Locked with select_for_update() when a new invoice number is handed out."""

    year = models.PositiveIntegerField(unique=True)
    last_number = models.PositiveIntegerField(default=0)

    def __str__(self):
        return f"{self.year}: {self.last_number}"


class Payment(models.Model):
    METHOD_CHOICES = [("reference", "Reference"), ("amount_name", "Amount and name"), ("manual", "Manual"), ("online", "Online payment page"), ("stripe", "Stripe")]

    booking_date = models.DateField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    counterparty_name = models.CharField(max_length=200, blank=True)
    counterparty_account = models.CharField(max_length=64, blank=True)
    message = models.TextField(blank=True)
    matched_invoice = models.ForeignKey(Invoice, null=True, blank=True, on_delete=models.SET_NULL, related_name="payments")
    match_method = models.CharField(max_length=20, choices=METHOD_CHOICES, blank=True)
    imported_from = models.CharField(max_length=200, blank=True)
    upload_batch = models.CharField(max_length=40, blank=True, db_index=True, help_text="Set by /bank/upload; the review page shows one batch.")
    line_hash = models.CharField(max_length=64, unique=True, null=True, blank=True, help_text="Hash of the source line, for idempotent imports.")

    class Meta:
        ordering = ["-booking_date", "-id"]

    def __str__(self):
        return f"{self.booking_date} {self.amount}"


class Reminder(models.Model):
    """One reminder e-mail sent by the n8n daily workflow (overdue invoice or renewal notice)."""

    KIND_CHOICES = [("invoice", "Overdue invoice"), ("renewal", "Renewal notice"), ("expired", "Subscription ended")]

    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    invoice = models.ForeignKey(Invoice, null=True, blank=True, on_delete=models.CASCADE, related_name="reminders")
    account = models.ForeignKey("accounts.Account", null=True, blank=True, on_delete=models.CASCADE, related_name="reminders")
    period_end = models.DateField(null=True, blank=True, help_text="Renewals: the account end date the notice was about.")
    number = models.PositiveSmallIntegerField(help_text="1 = first reminder, 2 = second.")
    sent_on = models.DateField()
    test_mode = models.BooleanField(default=False, help_text="Sent to the test mailbox, not to the customer.")

    class Meta:
        ordering = ["-sent_on", "-id"]

    def __str__(self):
        target = self.invoice.number if self.invoice_id else f"account {self.account_id}"
        return f"{self.get_kind_display()} #{self.number} {target} {self.sent_on}"
