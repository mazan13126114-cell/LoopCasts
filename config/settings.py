"""Django settings for LoopCasts Admin. Values come from environment variables (.env locally)."""
import os
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


DEBUG = env_bool("DEBUG", True)
SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-insecure-key-change-me" if DEBUG else "")
if not SECRET_KEY:
    raise RuntimeError("SECRET_KEY must be set when DEBUG is false")

ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]
CSRF_TRUSTED_ORIGINS = [o.strip() for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",") if o.strip()]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "apps.core",
    "apps.customers",
    "apps.orders",
    "apps.billing",
    "apps.accounts",
    "apps.courses",
    "apps.marketing",
    "apps.imports",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context.site",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# SQLite locally, Postgres in production (set DATABASE_URL).
DATABASES = {
    "default": dj_database_url.config(
        default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}", conn_max_age=600
    )
}
if DATABASES["default"]["ENGINE"] == "django.db.backends.sqlite3":
    # n8n sends several requests at once; wait for the lock and take it at the start of a transaction
    # instead of failing with "database is locked".
    DATABASES["default"].setdefault("OPTIONS", {}).update({"timeout": 20, "transaction_mode": "IMMEDIATE"})

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en"
TIME_ZONE = "Europe/Brussels"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"] if (BASE_DIR / "static").exists() else []
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
        if DEBUG
        else "whitenoise.storage.CompressedManifestStaticFilesStorage"
    },
}
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Raw private data and generated reports (both are git-ignored).
RAW_DATA_DIR = BASE_DIR / "data" / "raw"
REPORTS_DIR = BASE_DIR / "data" / "reports"

if not DEBUG:
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")  # Render terminates HTTPS in front of gunicorn
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_REDIRECT_EXEMPT = [r"^health/$"]  # the platform health check talks plain HTTP
    SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS", 60 * 60 * 24 * 30))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"

# Render sets this variable to the public host name of the service.
RENDER_HOST = os.environ.get("RENDER_EXTERNAL_HOSTNAME")
if RENDER_HOST:
    ALLOWED_HOSTS.append(RENDER_HOST)
    CSRF_TRUSTED_ORIGINS.append(f"https://{RENDER_HOST}")

# DEMO_MODE=true marks a public demo: it shows a banner and must only ever contain fake data.
DEMO_MODE = env_bool("DEMO_MODE", False)

# Company details printed on invoices (placeholders: set real values in .env, never commit them).
COMPANY_NAME = os.environ.get("COMPANY_NAME", "LoopCasts")
COMPANY_ADDRESS = os.environ.get("COMPANY_ADDRESS", "Example street 1, 9000 Gent, Belgium")
COMPANY_VAT = os.environ.get("COMPANY_VAT", "BE0000.000.000")
COMPANY_IBAN = os.environ.get("COMPANY_IBAN", "BE00 1234 5678 9012")
COMPANY_BIC = os.environ.get("COMPANY_BIC", "KREDBEBB")

# n8n webhooks that send the invoice and payment e-mails. Empty = no webhook is called.
N8N_INVOICE_WEBHOOK = os.environ.get("N8N_INVOICE_WEBHOOK", "")
N8N_PAYMENT_WEBHOOK = os.environ.get("N8N_PAYMENT_WEBHOOK", "")

# Stripe Checkout. A test key (sk_test_...) simulates payments. Empty = the simulated Pay button is used.
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "").strip()
# Signing secret of the Stripe webhook (whsec_...). Empty = webhook switched off; the return page still checks.
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "").strip()

# API that n8n calls (/api/n8n/). Empty key = API switched off.
N8N_API_KEY = os.environ.get("N8N_API_KEY", "")
# Daily reminders: test mode (all mail to REMINDERS_TEST_EMAIL) unless REMINDERS_LIVE=true.
REMINDERS_LIVE = env_bool("REMINDERS_LIVE", False)
REMINDERS_TEST_EMAIL = os.environ.get("REMINDERS_TEST_EMAIL", "")
REMINDERS_DAILY_CAP = int(os.environ.get("REMINDERS_DAILY_CAP", "20"))
# false (default): the daily n8n run only counts ended subscriptions; switch them off with `manage.py expire_accounts`.
ACCOUNTS_EXPIRE_AUTOMATIC = env_bool("ACCOUNTS_EXPIRE_AUTOMATIC", False)
# Telegram bot: only this Telegram user/chat id gets answers. Empty = bot refuses everyone.
TELEGRAM_ALLOWED_CHAT_ID = os.environ.get("TELEGRAM_ALLOWED_CHAT_ID", "").strip()

# E-mail: the console backend prints messages (including set-password links) in the terminal.
EMAIL_BACKEND = os.environ.get("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "no-reply@loopcasts.example")
SITE_URL = os.environ.get("SITE_URL") or (f"https://{os.environ['RENDER_EXTERNAL_HOSTNAME']}" if os.environ.get("RENDER_EXTERNAL_HOSTNAME") else "http://127.0.0.1:8000")

PASSWORD_RESET_TIMEOUT = 60 * 60 * 24 * 7  # set-password links work for 7 days
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "customer_home"
LOGOUT_REDIRECT_URL = "login"
