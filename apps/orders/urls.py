from django.urls import path

from . import views

urlpatterns = [
    path("", views.order_form, name="order_form"),
    path("confirmation/", views.order_confirmation, name="order_confirmation"),
    path("pay/<str:token>/", views.invoice_pay, name="invoice_pay"),
]
