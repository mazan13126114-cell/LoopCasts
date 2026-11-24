from django.urls import path

from . import views

urlpatterns = [
    path("fix/", views.fix_issues, name="fix_issues"),
    path("fix/save/", views.save_rule, name="fix_save_rule"),
    path("fix/rerun/", views.rerun_imports, name="fix_rerun"),
]
