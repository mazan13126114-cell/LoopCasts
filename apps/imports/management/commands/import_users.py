from apps.imports.importers import users

from ._base import ImportCommand


class Command(ImportCommand):
    help = "Import website members from the phpMyAdmin dump (parsed, never executed; passwords ignored). Idempotent, --dry-run."
    command_name = "import_users"
    runner = staticmethod(users.run)
