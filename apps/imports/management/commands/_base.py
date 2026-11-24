import json

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.imports.common import finish_run, new_run_id, rule_cache


class ImportCommand(BaseCommand):
    """Base class: --dry-run runs everything and rolls back; output is counts only."""

    command_name = ""
    runner = None  # function(raw_dir, run_id) -> stats dict

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Do everything, then roll back. Nothing is saved.")
        parser.add_argument("--raw-dir", default=str(settings.RAW_DATA_DIR), help="Folder with the raw files (read only).")

    def handle(self, *args, **opts):
        if settings.DEMO_MODE:
            raise CommandError("Imports of real files are disabled in DEMO_MODE: the public demo may only contain fake data.")
        run_id = new_run_id()
        try:
            with transaction.atomic(), rule_cache():
                stats = type(self).runner(opts["raw_dir"], run_id)
                finish_run(self.command_name, run_id, stats, opts["dry_run"])
        except FileNotFoundError as exc:
            raise CommandError(f"Raw file not found: {exc.filename}") from None
        label = "DRY RUN (nothing saved)" if opts["dry_run"] else "saved"
        self.stdout.write(f"{self.command_name}: {label}")
        self.stdout.write(json.dumps(stats, indent=2, default=str))
        return None
