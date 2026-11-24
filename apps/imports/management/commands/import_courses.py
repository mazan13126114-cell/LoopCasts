from apps.imports.importers import courses

from ._base import ImportCommand


class Command(ImportCommand):
    help = "Import the course catalogue and the Vimeo export (idempotent, --dry-run)."
    command_name = "import_courses"
    runner = staticmethod(courses.run)
