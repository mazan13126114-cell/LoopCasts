"""Activating accounts after payment, and the one-time set-password link."""
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .models import Account


def period_for(product_code, start: date):
    """End date for a product bought on `start`. Single courses do not expire (assumption: lifetime access to that course)."""
    if product_code == "monthly":
        return start + relativedelta(months=1)
    if product_code in ("yearly", "team"):
        return start + relativedelta(years=1)
    return None


def ensure_user(customer):
    """Django login user for a customer. New users get an unusable password until the set-password link is used."""
    if customer.user_id:
        return customer.user
    User = get_user_model()
    user, created = User.objects.get_or_create(username=customer.email[:150], defaults={"email": customer.email})
    if created:
        user.set_unusable_password()
        user.save()
    customer.user = user
    customer.save(update_fields=["user"])
    return user


def set_password_link(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)  # becomes invalid as soon as the password changes: one time only
    return settings.SITE_URL.rstrip("/") + reverse("set_password", kwargs={"uidb64": uid, "token": token})


def send_set_password_email(customer):
    """E-mail stand-in: with the console e-mail backend the message (and the link) is printed in the console."""
    user = ensure_user(customer)
    link = set_password_link(user)
    send_mail(
        "Your LoopCasts account",
        f"Welcome to LoopCasts!\n\nSet your password here (the link works once):\n{link}\n",
        settings.DEFAULT_FROM_EMAIL, [customer.email],
    )
    return link


def activate_account(order, start=None, notify=True):
    """Create or extend the Account for a paid order and (for new accounts) send the set-password link."""
    start = start or date.today()
    customer, product = order.customer, order.product
    ensure_user(customer)
    account = (
        Account.objects.filter(customer=customer, product=product, active=True)
        .exclude(end_date__lt=start).order_by("-end_date").first()
    )
    if account is not None and account.end_date is not None and period_for(product.code, start):
        # Renewal: extend from the current end date so no paid time is lost.
        account.end_date = period_for(product.code, account.end_date)
        account.save(update_fields=["end_date"])
        return account
    account = Account.objects.create(
        customer=customer, product=product, start_date=start, end_date=period_for(product.code, start),
        active=True, seats_used=1, must_reset_password=not customer.user.has_usable_password(),
    )
    if notify and account.must_reset_password:
        send_set_password_email(customer)
    return account


def expire_accounts(today, dry_run=False):
    """Switch off active accounts whose end date is before `today`. Returns the number of accounts affected."""
    qs = Account.objects.filter(active=True, end_date__lt=today)
    n = qs.count()
    if not dry_run:
        qs.update(active=False)
    return n


def renewal_candidates(today, days=30):
    """Active accounts that end within `days` days and were not renewed yet.

    Not renewed = no other active account of the same product with a later end date.
    Single courses have no end date, so they never appear here.
    """
    soon = Account.objects.filter(
        active=True, end_date__gte=today, end_date__lte=today + timedelta(days=days)
    ).select_related("customer", "product")
    return [
        acc for acc in soon.order_by("end_date")
        if not Account.objects.filter(customer=acc.customer, product=acc.product, active=True, end_date__gt=acc.end_date).exists()
    ]
