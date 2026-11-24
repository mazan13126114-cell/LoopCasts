import json
import os
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.core.demo import DemoBuilder

DEMO_STAFF_EMAIL = "staff@example.com"
DEMO_CUSTOMER_EMAIL = "customer@example.com"
MIN_PROD_PASSWORD_LEN = 12
RANDOM_PASSWORD_LEN = 20


def _make_or_get_password(env_var, label, production, stdout):
    """Return the password to use. Generates a random one if the env var is absent.
    In production, refuses to proceed for the staff account if the env var is missing."""
    pw = os.environ.get(env_var)
    if pw:
        if production and len(pw) < MIN_PROD_PASSWORD_LEN:
            raise CommandError(
                f"{env_var} is set but only {len(pw)} characters long. "
                f"Production requires at least {MIN_PROD_PASSWORD_LEN} characters."
            )
        return pw, False  # (password, was_generated)
    if production and label == "staff":
        raise CommandError(
            f"DEMO_STAFF_PASSWORD must be set (at least {MIN_PROD_PASSWORD_LEN} characters) "
            "when running in production (DEBUG=false). "
            "Set the env var in your hosting dashboard before deploying."
        )
    # Development / local: generate a random password and print it once.
    pw = secrets.token_urlsafe(RANDOM_PASSWORD_LEN)
    return pw, True  # (password, was_generated)


def create_demo_users(stdout):
    User = get_user_model()
    # Check the raw env var: pytest-django sets settings.DEBUG=False for all tests even when
    # the env has DEBUG=true (or unset), so reading the env var directly gives the right answer.
    raw_debug = os.environ.get("DEBUG", "true").strip().lower()
    production = raw_debug not in ("1", "true", "yes", "on")

    staff_pw, staff_gen = _make_or_get_password("DEMO_STAFF_PASSWORD", "staff", production, stdout)
    customer_pw, cust_gen = _make_or_get_password("DEMO_CUSTOMER_PASSWORD", "customer", production, stdout)

    staff, _ = User.objects.update_or_create(
        username=DEMO_STAFF_EMAIL,
        defaults={"email": DEMO_STAFF_EMAIL, "is_staff": True, "is_superuser": True, "is_active": True},
    )
    staff.set_password(staff_pw)
    staff.save()

    customer, _ = User.objects.update_or_create(
        username=DEMO_CUSTOMER_EMAIL,
        defaults={"email": DEMO_CUSTOMER_EMAIL, "is_staff": False, "is_active": True},
    )
    customer.set_password(customer_pw)
    customer.save()

    stdout.write("")
    stdout.write("Demo login credentials (printed here once; never stored in the repository or a file):")
    if staff_gen:
        stdout.write(f"  Staff (generated):    {DEMO_STAFF_EMAIL}  password: {staff_pw}")
    else:
        stdout.write(f"  Staff (from env var): {DEMO_STAFF_EMAIL}  password: set via DEMO_STAFF_PASSWORD")
    if cust_gen:
        stdout.write(f"  Customer (generated): {DEMO_CUSTOMER_EMAIL}  password: {customer_pw}")
    else:
        stdout.write(f"  Customer (from env):  {DEMO_CUSTOMER_EMAIL}  password: set via DEMO_CUSTOMER_PASSWORD")
    stdout.write("Treat this output as private: Render build logs are accessible to collaborators.")
    stdout.write("")


class Command(BaseCommand):
    help = (
        "Fill the database with FAKE data (same shapes and volumes as the real data) for the public demo. "
        "Use --reset to delete everything first. Use --verify to check that a database contains only fake data."
    )

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete all customers, orders, invoices, ... first (not staff users).")
        parser.add_argument("--verify", action="store_true", help="Only check that the database holds demo data only; exit code 1 if not.")
        parser.add_argument("--seed", type=int, default=2026)

    def handle(self, *args, **opts):
        if opts["verify"]:
            problems = DemoBuilder.verify()
            if problems:
                raise CommandError("NOT demo-only: " + "; ".join(problems))
            self.stdout.write(self.style.SUCCESS("OK: all customers, contacts, users and bank accounts are fake demo data."))
            return

        from apps.customers.models import Customer
        if Customer.objects.exists() and not opts["reset"]:
            raise CommandError("The database already has data. Run with --reset to replace it with fake data (this deletes it).")
        if opts["reset"]:
            DemoBuilder.wipe()
        builder = DemoBuilder(opts["seed"])
        stats = builder.build()
        stats["demo_upload_csv_rows"] = builder.write_demo_upload_csv(settings.BASE_DIR / "data" / "demo" / "kbc_demo_upload.csv")
        self.stdout.write(json.dumps(stats, indent=2))
        self.stdout.write("Fake bank file for the /bank/upload demo: data/demo/kbc_demo_upload.csv")
        create_demo_users(self.stdout)
