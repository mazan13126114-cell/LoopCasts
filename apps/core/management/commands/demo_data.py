import json
import os

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.core.demo import DemoBuilder

DEMO_STAFF_EMAIL = "staff@example.com"
DEMO_CUSTOMER_EMAIL = "customer@example.com"


def create_demo_users(stdout):
    User = get_user_model()
    staff_pw = os.environ.get("DEMO_STAFF_PASSWORD", "demo-staff-change-me")
    customer_pw = os.environ.get("DEMO_CUSTOMER_PASSWORD", "demo-customer-change-me")

    staff, created = User.objects.update_or_create(
        username=DEMO_STAFF_EMAIL,
        defaults={"email": DEMO_STAFF_EMAIL, "is_staff": True, "is_active": True},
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
    stdout.write("Demo login credentials (printed once; not stored in the repository):")
    stdout.write(f"  Staff:    {DEMO_STAFF_EMAIL}  password: {staff_pw}")
    stdout.write(f"  Customer: {DEMO_CUSTOMER_EMAIL}  password: {customer_pw}")
    stdout.write("Set DEMO_STAFF_PASSWORD and DEMO_CUSTOMER_PASSWORD env vars to change them.")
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
