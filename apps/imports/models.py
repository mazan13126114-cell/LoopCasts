from django.db import models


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
