from django.contrib import admin

from .models import ImportIssue, MappingRule


@admin.register(ImportIssue)
class ImportIssueAdmin(admin.ModelAdmin):
    list_display = ("run_id", "source_file", "row_ref", "field", "problem", "severity", "resolved", "created_at")
    list_filter = ("severity", "resolved", "source_file", "run_id")
    search_fields = ("source_file", "field", "problem", "raw_value")
    date_hierarchy = "created_at"


@admin.register(MappingRule)
class MappingRuleAdmin(admin.ModelAdmin):
    list_display = ("field", "raw_value", "target_value", "notes", "created_at")
    list_filter = ("field",)
    search_fields = ("raw_value", "target_value", "notes")
    date_hierarchy = "created_at"
