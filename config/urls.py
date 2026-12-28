from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from apps.billing import api_n8n as billing_api
from apps.billing import views as billing_views
from apps.core import views as core_views

urlpatterns = [
    path("health/", core_views.health, name="health"),
    path("about/", core_views.about, name="about"),
    path("admin/", admin.site.urls),
    path("order/", include("apps.orders.urls")),
    path("accounts/", include("apps.accounts.urls")),
    path("bank/", include("apps.billing.urls")),
    path("imports/", include("apps.imports.urls")),
    path("courses/", include("apps.courses.urls")),
    path("newsletter/", include("apps.marketing.urls")),
    path("api/n8n/", include("apps.billing.urls_api")),
    path("stripe/webhook/", billing_api.stripe_webhook, name="stripe_webhook"),
    path("dashboard/", billing_views.dashboard, name="dashboard"),
    path("", RedirectView.as_view(pattern_name="order_form", permanent=False)),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
