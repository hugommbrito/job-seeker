"""What an internal host is served: the admin, and the health check. See `config.admin_host`."""

from django.urls import path
from django.views.generic import RedirectView

from apps.accounts.demo import demo_denied
from apps.operations.views import health
from config.admin import site

urlpatterns = [
    path("health", health, name="health"),
    path("admin/", site.urls),
    path("", demo_denied(RedirectView.as_view(url="/admin/")), name="admin-root"),
]
