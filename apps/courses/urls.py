from django.urls import path

from . import views

urlpatterns = [
    path("", views.catalogue, name="course_catalogue"),
    path("my/", views.my_courses, name="my_courses"),
]
