from django.conf import settings


def site(request):
    """Makes DEMO_MODE available in every template (for the 'fake data' banner)."""
    return {"DEMO_MODE": settings.DEMO_MODE}
