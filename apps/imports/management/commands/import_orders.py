from apps.imports.importers import orders

from ._base import ImportCommand


class Command(ImportCommand):
    help = "Import orders 2025 and 2026 from the Excel files (idempotent, supports --dry-run)."
    command_name = "import_orders"
    runner = staticmethod(orders.run)
