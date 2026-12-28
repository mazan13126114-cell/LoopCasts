import pytest


@pytest.fixture(autouse=True)
def _no_real_stripe(settings):
    """Tests never use the Stripe key from .env; Stripe tests set a fake one themselves."""
    settings.STRIPE_SECRET_KEY = ""
    settings.STRIPE_WEBHOOK_SECRET = ""
