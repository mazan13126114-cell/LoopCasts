import csv

from django.contrib.admin.views.decorators import staff_member_required
from django.http import Http404, HttpResponse
from django.shortcuts import render

from . import services


def unsubscribe(request, token):
    """One-click unsubscribe from the link in the newsletter. GET asks, POST does it (mail scanners only GET)."""
    email = services.email_from_token(token)
    if email is None:
        raise Http404
    done = False
    if request.method == "POST":
        services.unsubscribe(email, "unsubscribe link")
        done = True
    return render(request, "marketing/unsubscribe.html", {"done": done})


@staff_member_required
def export_sendable(request):
    """CSV for the newsletter tool: only addresses that may be mailed, each with its own unsubscribe link."""
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = 'attachment; filename="newsletter_sendable.csv"'
    w = csv.writer(resp)
    w.writerow(["email", "first_name", "unsubscribe_url"])
    for c in services.sendable_contacts():
        w.writerow([c.email, c.first_name, services.unsubscribe_url(c.email)])
    return resp
