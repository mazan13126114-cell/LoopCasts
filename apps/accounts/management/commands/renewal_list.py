import csv
from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.services import renewal_candidates


class Command(BaseCommand):
    help = (
        "List accounts that end soon and are not yet renewed, as data/reports/renewal_list.csv (private, git-ignored). "
        "The console only shows counts. --dry-run counts without writing the file."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Count only, do not write the CSV.")
        parser.add_argument("--days", type=int, default=30, help="Look-ahead window in days (default 30).")
        parser.add_argument("--as-of", help="Pretend today is this date (YYYY-MM-DD).")

    def handle(self, *args, **opts):
        today = date.fromisoformat(opts["as_of"]) if opts["as_of"] else timezone.localdate()
        rows = renewal_candidates(today, opts["days"])
        by_product = {}
        for acc in rows:
            code = acc.product.code if acc.product else "unknown"
            by_product[code] = by_product.get(code, 0) + 1
        if opts["dry_run"]:
            self.stdout.write(f"DRY RUN: {len(rows)} renewal(s) in the next {opts['days']} days from {today:%d/%m/%Y}: {by_product}")
            return
        settings.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        path = settings.REPORTS_DIR / "renewal_list.csv"
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["email", "name", "company", "product", "end_date", "price_excl"])
            for acc in rows:
                c = acc.customer
                w.writerow([c.email, c.name, c.company, acc.product.code if acc.product else "", acc.end_date.isoformat(),
                            acc.product.price_excl if acc.product else ""])
        self.stdout.write(f"{len(rows)} renewal(s) written to data/reports/renewal_list.csv: {by_product}")
