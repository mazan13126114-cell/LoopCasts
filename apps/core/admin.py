from django.contrib import admin

from .models import MCPAudit


@admin.register(MCPAudit)
class MCPAuditAdmin(admin.ModelAdmin):
    list_display = ("created_at", "tool", "object_type", "object_id", "summary")
    list_filter = ("tool", "object_type")
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
