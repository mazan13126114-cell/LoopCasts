"""Small API for n8n under /api/n8n/, protected by a bearer key (N8N_API_KEY)."""
import hmac
import json
from functools import wraps

from django.conf import settings
from django.http import JsonResponse
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from . import bot, reminders
from .notify import absolute
from .payment_link import payment_url
from .reference import reference_or_blank


def require_api_key(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        key = settings.N8N_API_KEY
        if not key:
            return JsonResponse({"error": "API disabled: N8N_API_KEY is not set"}, status=503)
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer ") or not hmac.compare_digest(auth[7:].strip(), key):
            return JsonResponse({"error": "Unauthorized"}, status=401)
        return view(request, *args, **kwargs)
    return csrf_exempt(wrapper)


def _test_note(email):
    return "" if settings.REMINDERS_LIVE else f"TEST MODE - this would have gone to {reminders.mask_email(email)}"


@require_api_key
@require_GET
def reminders_due(request):
    if not settings.REMINDERS_LIVE and not settings.REMINDERS_TEST_EMAIL:
        return JsonResponse({"error": "Test mode is on but REMINDERS_TEST_EMAIL is empty"}, status=503)
    today = timezone.localdate()
    invoices = [{
        "invoice_id": inv.pk,
        "invoice_number": inv.number,
        "issue_date": inv.issue_date.strftime("%d/%m/%Y"),
        "days_overdue": (today - inv.issue_date).days,
        "total": f"{inv.total:.2f}",
        "payment_reference": reference_or_blank(inv.number),
        "payment_url": payment_url(inv),
        "reminder_number": inv.sent + 1,
        "send_to": reminders.recipient(inv.customer.email),
        "test_note": _test_note(inv.customer.email),
    } for inv in reminders.invoices_due(today)]
    renewals = [{
        "account_id": acc.pk,
        "product_name": acc.product.name,
        "end_date": acc.end_date.strftime("%d/%m/%Y"),
        "days_left": (acc.end_date - today).days,
        "notice_number": acc.notice_number,
        "renew_url": absolute(reverse("order_form")) + f"?product={acc.product.code}",
        "send_to": reminders.recipient(acc.customer.email),
        "test_note": _test_note(acc.customer.email),
    } for acc in reminders.renewals_due(today)]
    return JsonResponse({
        "date": today.isoformat(),
        "test_mode": reminders.test_mode(),
        "invoices": invoices,
        "renewals": renewals,
        "counts": {"invoices": len(invoices), "renewals": len(renewals)},
        "needs_personal_follow_up": reminders.needs_follow_up(today).count(),
    })


@require_api_key
@require_POST
def reminder_sent(request):
    try:
        body = json.loads(request.body or b"{}")
        kind, target_id = body["kind"], int(body["id"])
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"error": 'Send JSON like {"kind": "invoice", "id": 41}'}, status=400)
    try:
        reminder, created = reminders.record(kind, target_id, timezone.localdate())
    except LookupError as exc:
        return JsonResponse({"error": str(exc)}, status=404)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    return JsonResponse({"recorded": True, "already_recorded": not created, "reminder_number": reminder.number})


@require_api_key
@require_POST
def telegram_bot(request):
    try:
        body = json.loads(request.body or b"{}")
        chat_id, text = str(body["chat_id"]), str(body.get("text", ""))
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"error": 'Send JSON like {"chat_id": 123, "text": "/help"}'}, status=400)
    allowed = settings.TELEGRAM_ALLOWED_CHAT_ID
    if not allowed or not hmac.compare_digest(chat_id, allowed):
        return JsonResponse({"error": "This chat is not allowed"}, status=403)
    return JsonResponse({"reply": bot.handle(text, timezone.localdate())})


@csrf_exempt
@require_POST
def stripe_webhook(request):
    """Stripe calls this when a checkout is paid. Signed with STRIPE_WEBHOOK_SECRET; Stripe is asked again before paying."""
    if not settings.STRIPE_WEBHOOK_SECRET:
        return JsonResponse({"error": "Stripe webhook not configured"}, status=503)
    from . import stripe_pay
    status = stripe_pay.handle_webhook(request.body, request.headers.get("Stripe-Signature", ""))
    return JsonResponse({"received": status == 200}, status=status)


@require_api_key
@require_POST
def expire_accounts(request):
    """Daily: switch off ended subscriptions; returns the customers to e-mail that their subscription ended."""
    if not settings.REMINDERS_LIVE and not settings.REMINDERS_TEST_EMAIL:
        return JsonResponse({"error": "Test mode is on but REMINDERS_TEST_EMAIL is empty"}, status=503)
    today = timezone.localdate()
    if not settings.ACCOUNTS_EXPIRE_AUTOMATIC:
        from apps.accounts.services import expire_accounts as count_due
        return JsonResponse({"date": today.isoformat(), "test_mode": reminders.test_mode(), "automatic": False,
                             "deactivated": f"0 (report only: {count_due(today, dry_run=True)} are past their end date; "
                                            "run manage.py expire_accounts to switch them off)",
                             "emails": [], "counts": {"emails": 0}})
    count, accounts = reminders.expire_due_accounts(today)
    emails = [{
        "account_id": acc.pk,
        "product_name": acc.product.name,
        "end_date": acc.end_date.strftime("%d/%m/%Y"),
        "renew_url": absolute(reverse("order_form")) + f"?product={acc.product.code}",
        "send_to": reminders.recipient(acc.customer.email),
        "test_note": _test_note(acc.customer.email),
    } for acc in accounts]
    return JsonResponse({"date": today.isoformat(), "test_mode": reminders.test_mode(),
                         "deactivated": count, "emails": emails, "counts": {"emails": len(emails)}})


@require_api_key
@require_POST
def newsletter_reply(request):
    """n8n posts each reply from the newsletter reply mailbox; Django decides what it means."""
    from django.utils.dateparse import parse_datetime

    from apps.marketing.services import handle_reply
    try:
        body = json.loads(request.body or b"{}")
        frm = str(body["from"])
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"error": 'Send JSON like {"message_id": "...", "from": "...", "subject": "...", "text": "..."}'}, status=400)
    received = parse_datetime(str(body.get("date") or "")) if body.get("date") else None
    reply, confirm = handle_reply(str(body.get("message_id") or ""), frm, str(body.get("subject") or ""),
                                  str(body.get("text") or ""), received)
    return JsonResponse({"action": reply.action, "send_confirmation": confirm,
                         "confirm_to": reply.sender if confirm else "",
                         "confirmations": [{"to": reply.sender}] if confirm else []})
