from django.db import models

from .textutil import norm_key


class MappingRule(models.Model):
    """Editable lookup data of the cleaning: 'this raw spelling means this value'.

    Staff can add rules in the admin or on the "Fix import issues" page; the next import uses them (no deploy needed).
    """

    FIELD_CHOICES = [
        ("country", "Country spelling -> ISO code (BE, NL, ...)"),
        ("product", "Product name -> product code (monthly, yearly, team, single)"),
        ("level", "Course level word -> beginner / intermediate / advanced"),
        ("month", "Month abbreviation -> month number (1-12)"),
        ("fill_colour", "Excel fill colour (ARGB, or 'none') -> invoice status (open, paid, paid_wrong_amount, cancelled)"),
    ]

    field = models.CharField(max_length=20, choices=FIELD_CHOICES)
    raw_value = models.CharField(max_length=200, help_text="Normalised on save: lowercase, no accents, single spaces.")
    target_value = models.CharField(max_length=100)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["field", "raw_value"]
        constraints = [models.UniqueConstraint(fields=["field", "raw_value"], name="uniq_mappingrule_field_raw")]

    def save(self, *args, **kwargs):
        self.raw_value = norm_key(self.raw_value)
        self.target_value = self.target_value.strip()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.field}: {self.raw_value} -> {self.target_value}"


class ImportRun(models.Model):
    """Counts-only statistics of the last real (non dry-run) run of each import command."""

    command = models.CharField(max_length=40, unique=True)
    run_id = models.CharField(max_length=40)
    finished_at = models.DateTimeField(auto_now=True)
    stats = models.JSONField(default=dict)

    def __str__(self):
        return f"{self.command} ({self.run_id})"


class ImportIssue(models.Model):
    SEVERITY_CHOICES = [("info", "Info"), ("warning", "Warning"), ("error", "Error")]

    run_id = models.CharField(max_length=40, db_index=True)
    source_file = models.CharField(max_length=300)
    row_ref = models.CharField(max_length=100, blank=True)
    field = models.CharField(max_length=100, blank=True)
    raw_value = models.TextField(blank=True)
    problem = models.CharField(max_length=300)
    severity = models.CharField(max_length=10, choices=SEVERITY_CHOICES, default="warning")
    resolved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "id"]

    def __str__(self):
        return f"{self.source_file}:{self.row_ref} {self.problem}"
