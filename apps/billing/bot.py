"""Read-only Telegram command bot. Replies go through Telegram, so names are masked and e-mails never shown."""
from datetime import timedelta

from apps.accounts.models import Account
from apps.orders.models import Order

from . import reminders
from .dashboard import collect
from .models import Invoice

MAX_LINES = 10

HELP = (
    "LoopCasts bot (read-only)\n"
    "/summary - key numbers\n"
    "/overdue - open invoices older than 30 days\n"
    "/pending - web orders not paid yet\n"
    "/expiring - accounts ending in 30 days\n"
    "/followup - invoices needing a personal follow-up\n"
    "/invoice 2026-0287 - status of one invoice"
)


def mask(name):
    name = (name or "").strip()
    return f"{name[0]}***" if name else "-"


def _more(total):
    return f"\n... and {total - MAX_LINES} more" if total > MAX_LINES else ""


def summary(today):
    d = collect(today)
    return (
        f"Summary {today:%d/%m/%Y}\n"
        f"Open invoices: {d['open_count']} (EUR {d['open_total']:.2f})\n"
        f"Older than 30 days: {d['old_count']} (EUR {d['old_total']:.2f})\n"
        f"Need personal follow-up: {d['follow_up_count']}\n"
        f"Web orders not paid yet: {d['new_web_order_count']}\n"
        f"Accounts ending in 30 days: {d['expiring_count']}\n"
        f"Active accounts past end date: {d['overdue_account_count']}"
    )


def overdue(today):
    qs = Invoice.objects.filter(status="open", issue_date__lt=today - timedelta(days=30)).order_by("issue_date")
    total = qs.count()
    lines = [f"{i.number} {i.issue_date:%d/%m/%Y} EUR {i.total} {mask(i.customer_name_snapshot)}" for i in qs[:MAX_LINES]]
    return f"Overdue invoices: {total}\n" + "\n".join(lines) + _more(total) if total else "No overdue invoices."


def pending(today):
    qs = Order.objects.filter(status__in=("pending", "invoiced"), source="web").select_related("customer", "product").order_by("order_date")
    total = qs.count()
    lines = [f"#{o.pk} {o.order_date:%d/%m/%Y} {o.product.name} EUR {o.total} {mask(str(o.customer))}" for o in qs[:MAX_LINES]]
    return f"Web orders not paid yet: {total}\n" + "\n".join(lines) + _more(total) if total else "No unpaid web orders."


def expiring(today):
    qs = Account.objects.filter(active=True, end_date__gte=today, end_date__lte=today + timedelta(days=30)).select_related("customer", "product").order_by("end_date")
    total = qs.count()
    lines = [f"{a.end_date:%d/%m/%Y} {a.product.name if a.product else '-'} {mask(str(a.customer))}" for a in qs[:MAX_LINES]]
    return f"Accounts ending in 30 days: {total}\n" + "\n".join(lines) + _more(total) if total else "No accounts ending in the next 30 days."


def followup(today):
    qs = reminders.needs_follow_up(today)
    total = qs.count()
    lines = [f"{i.number} EUR {i.total} {'on hold' if i.reminders_on_hold else '2 reminders sent'}" for i in qs[:MAX_LINES]]
    return f"Need a personal follow-up: {total}\n" + "\n".join(lines) + _more(total) if total else "Nothing to follow up."


def invoice(today, arg):
    if not arg:
        return "Usage: /invoice 2026-0287"
    matches = list(Invoice.objects.filter(number__iexact=arg.strip()))
    if not matches:
        return f"Invoice {arg} not found."
    out = []
    for i in matches:
        line = f"Invoice {i.number}: {i.get_status_display()}, EUR {i.total}, issued {i.issue_date:%d/%m/%Y}"
        if i.paid_date:
            line += f", paid {i.paid_date:%d/%m/%Y}"
        line += f", reminders sent: {i.reminders.count()}"
        out.append(line)
    if len(matches) > 1:
        out.append("Warning: this number is used more than once.")
    return "\n".join(out)


COMMANDS = {"/summary": summary, "/overdue": overdue, "/pending": pending, "/expiring": expiring, "/followup": followup}


def handle(text, today):
    parts = (text or "").strip().split(maxsplit=1)
    if not parts:
        return HELP
    cmd = parts[0].lower().split("@")[0]  # "/summary@LoopCastsBot" in group chats
    if cmd == "/invoice":
        return invoice(today, parts[1] if len(parts) > 1 else "")
    if cmd in COMMANDS:
        return COMMANDS[cmd](today)
    return HELP
