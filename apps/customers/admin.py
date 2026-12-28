from django.contrib import admin

from .models import Customer


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("email", "name", "company", "country", "vat_number", "created_at")
    search_fields = ("email", "name", "company", "vat_number")
    list_filter = ("country",)
    date_hierarchy = "created_at"
    ordering = ("-id",)  # newest first
