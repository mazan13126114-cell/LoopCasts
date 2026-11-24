from datetime import date

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.services import expire_accounts


class Command(BaseCommand):
    help = "Deactivate active accounts whose end date has passed. Use --dry-run to only count them."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Count only, change nothing.")
        parser.add_argument("--as-of", help="Pretend today is this date (YYYY-MM-DD).")

    def handle(self, *args, **opts):
        today = date.fromisoformat(opts["as_of"]) if opts["as_of"] else timezone.localdate()
        n = expire_accounts(today, dry_run=opts["dry_run"])
        verb = "would be deactivated" if opts["dry_run"] else "deactivated"
        self.stdout.write(f"{n} account(s) {verb} (end date before {today:%d/%m/%Y}).")
