from django.contrib import admin

from .models import NewsletterContact


@admin.register(NewsletterContact)
class NewsletterContactAdmin(admin.ModelAdmin):
    list_display = ("email", "first_name", "consent_status", "is_customer", "on_send_list", "added", "unsubscribed_at", "source")
    list_filter = ("consent_status", "is_customer", "on_send_list", "source")
    search_fields = ("email", "first_name")
    date_hierarchy = "added"
