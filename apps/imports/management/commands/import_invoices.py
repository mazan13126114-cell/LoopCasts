from apps.imports.importers import invoices

from ._base import ImportCommand


class Command(ImportCommand):
    help = "Import the invoice register (sheets 2026 and monthly), payment status from cell colour (idempotent, --dry-run)."
    command_name = "import_invoices"
    runner = staticmethod(invoices.run)
