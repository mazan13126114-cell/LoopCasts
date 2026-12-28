from django.contrib import admin
from django.contrib.auth import get_user_model
from django.contrib.auth.admin import UserAdmin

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


User = get_user_model()
admin.site.unregister(User)


@admin.register(User)
class NewestFirstUserAdmin(UserAdmin):
    ordering = ("-date_joined",)
    list_display = ("username", "email", "is_staff", "is_active", "date_joined")
