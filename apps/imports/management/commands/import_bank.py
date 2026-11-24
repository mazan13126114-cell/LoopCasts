from apps.imports.importers import bank

from ._base import ImportCommand


class Command(ImportCommand):
    help = "Import incoming payments from the KBC CSV export (idempotent, --dry-run). Balance is not stored."
    command_name = "import_bank"
    runner = staticmethod(bank.run)
