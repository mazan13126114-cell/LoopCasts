import pytest


@pytest.fixture(autouse=True)
def _no_real_mollie(settings):
    """Tests never use the Mollie key from .env; Mollie tests set a fake one themselves."""
    settings.MOLLIE_API_KEY = ""
