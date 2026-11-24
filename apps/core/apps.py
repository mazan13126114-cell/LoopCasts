from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.core'

    def ready(self):
        from django.conf import settings
        if not settings.DEBUG:
            raw = settings.BASE_DIR / "data" / "raw"
            if raw.exists():
                raise RuntimeError(
                    "STARTUP REFUSED: data/raw/ exists on the production server. "
                    "The public demo must contain only fake data. Remove data/raw/ before deploying."
                )
