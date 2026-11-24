import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.core.demo import DemoBuilder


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
