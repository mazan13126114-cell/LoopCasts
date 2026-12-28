from django.urls import path

from . import api_n8n

urlpatterns = [
    path("reminders/due/", api_n8n.reminders_due, name="api_reminders_due"),
    path("reminders/", api_n8n.reminder_sent, name="api_reminder_sent"),
    path("bot/", api_n8n.telegram_bot, name="api_telegram_bot"),
    path("accounts/expire/", api_n8n.expire_accounts, name="api_expire_accounts"),
    path("newsletter/reply/", api_n8n.newsletter_reply, name="api_newsletter_reply"),
]
