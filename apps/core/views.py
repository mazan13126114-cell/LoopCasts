from django.db import connection
from django.http import JsonResponse
from django.shortcuts import render


def health(request):
    """Used by the hosting platform: 200 when the app and the database answer, 503 otherwise. Shows no data."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except Exception:  # any database problem means "not healthy"
        return JsonResponse({"status": "error"}, status=503)
    return JsonResponse({"status": "ok"})


def about(request):
    return render(request, "core/about.html")
