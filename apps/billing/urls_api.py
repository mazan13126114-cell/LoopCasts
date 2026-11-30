from django.urls import path

from . import api_n8n

urlpatterns = [
    path("reminders/due/", api_n8n.reminders_due, name="api_reminders_due"),
    path("reminders/", api_n8n.reminder_sent, name="api_reminder_sent"),
]
