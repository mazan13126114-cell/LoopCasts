from django.db import models


class MCPAudit(models.Model):
    """One row per change made through an MCP write tool. Stores field names, never personal values."""

    tool = models.CharField(max_length=60)
    object_type = models.CharField(max_length=40)
    object_id = models.CharField(max_length=40)
    summary = models.CharField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "MCP audit entry"
        verbose_name_plural = "MCP audit log"

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.tool} {self.object_type}#{self.object_id}"
