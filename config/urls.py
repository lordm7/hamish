"""Root URL configuration.

Pages go inside i18n_patterns, so they get a language prefix (/en/..., /ar/...).
Machine endpoints such as /healthz stay outside, so uptime checks never redirect.
"""

from django.conf.urls.i18n import i18n_patterns
from django.contrib import admin
from django.urls import path

from web.views.health import healthz

urlpatterns = [
    path("healthz", healthz, name="healthz"),
]

# Pages (later tasks add more here).
urlpatterns += i18n_patterns(
    path("admin/", admin.site.urls),
)
