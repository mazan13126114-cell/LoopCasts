from django.shortcuts import get_object_or_404, redirect, render

from .forms import OrderForm
from .models import Order
from .services import create_pending_order

SESSION_KEY = "last_order_id"


def order_form(request):
    form = OrderForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        order = create_pending_order(form.cleaned_data)
        request.session[SESSION_KEY] = order.pk  # the confirmation is only shown to the person who ordered
        return redirect("order_confirmation")
    return render(request, "orders/order_form.html", {"form": form})


def order_confirmation(request):
    order_id = request.session.get(SESSION_KEY)
    if not order_id:
        return redirect("order_form")
    order = get_object_or_404(Order.objects.select_related("product", "course", "customer"), pk=order_id)
    return render(request, "orders/order_confirmation.html", {"order": order})
