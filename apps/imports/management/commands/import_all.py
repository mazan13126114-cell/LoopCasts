from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

ORDER = ["import_courses", "import_orders", "import_invoices", "import_bank", "import_users", "import_newsletter"]


class Command(BaseCommand):
    help = "Run every import in the right order. Safe to run many times (idempotent). --dry-run rolls everything back."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--raw-dir", default=str(settings.RAW_DATA_DIR))

    def handle(self, *args, **opts):
        if settings.DEMO_MODE:
            raise CommandError("Imports of real files are disabled in DEMO_MODE: the public demo may only contain fake data.")
        with transaction.atomic():
            for name in ORDER:
                self.stdout.write(f"== {name}")
                # Output of each command is counts only; it is shown by the command itself.
                call_command(name, raw_dir=opts["raw_dir"], dry_run=False, stdout=self.stdout)
            if opts["dry_run"]:
                transaction.set_rollback(True)
                self.stdout.write(self.style.WARNING("DRY RUN: everything rolled back."))
