from apps.imports.importers import newsletter

from ._base import ImportCommand


class Command(ImportCommand):
    help = "Import the newsletter master list (deduplicated) and the unsubscribe .eml replies (idempotent, --dry-run)."
    command_name = "import_newsletter"
    runner = staticmethod(newsletter.run)
