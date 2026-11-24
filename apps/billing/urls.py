from django.urls import path

from . import views

urlpatterns = [
    path("upload/", views.bank_upload, name="bank_upload"),
    path("review/<str:batch>/", views.bank_review, name="bank_review"),
    path("review/<str:batch>/confirm/", views.bank_confirm, name="bank_confirm"),
]
