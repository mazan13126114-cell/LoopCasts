from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from apps.accounts.models import Account

from .models import Course


def catalogue(request):
    courses = Course.objects.filter(status="live").order_by("title")
    return render(request, "courses/catalogue.html", {"courses": courses})


@login_required
def my_courses(request):
    customer = getattr(request.user, "customer", None)
    courses = []
    if customer is not None:
        from django.utils import timezone
        today = timezone.localdate()
        active_accounts = Account.objects.filter(
            customer=customer, active=True
        ).select_related("product")
        # Subscription (yearly/monthly/team) gives access to all live courses.
        # Single-course accounts give access only to the course linked to the order.
        all_courses = any(
            acc.product and acc.product.code in ("yearly", "monthly", "team")
            for acc in active_accounts
            if acc.end_date is None or acc.end_date >= today
        )
        if all_courses:
            courses = list(Course.objects.filter(status="live").order_by("title"))
        else:
            # Collect courses from single-course orders
            from apps.orders.models import Order
            course_ids = set(
                Order.objects.filter(
                    customer=customer, status="paid", course__isnull=False
                ).values_list("course_id", flat=True)
            )
            courses = list(Course.objects.filter(pk__in=course_ids, status="live").order_by("title"))
    return render(request, "courses/my_courses.html", {"courses": courses, "customer": customer})
