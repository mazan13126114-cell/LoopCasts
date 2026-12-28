from django.contrib import admin

from .models import NewsletterContact, NewsletterReply


@admin.register(NewsletterContact)
class NewsletterContactAdmin(admin.ModelAdmin):
    list_display = ("email", "first_name", "consent_status", "is_customer", "on_send_list", "added", "unsubscribed_at", "source")
    list_filter = ("consent_status", "is_customer", "on_send_list", "source")
    search_fields = ("email", "first_name")
    date_hierarchy = "added"


@admin.register(NewsletterReply)
class NewsletterReplyAdmin(admin.ModelAdmin):
    list_display = ("created_at", "action", "resolved", "sender", "subject")
    list_filter = ("action", "resolved")
    search_fields = ("sender", "subject")
    readonly_fields = ("message_id", "sender", "subject", "snippet", "received_at", "action", "created_at")
