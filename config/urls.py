"""Root URL configuration.

Pages go inside i18n_patterns, so they get a language prefix (/en/..., /ar/...).
Machine endpoints such as /healthz stay outside, so uptime checks never redirect.
"""

from django.conf import settings
from django.conf.urls.i18n import i18n_patterns
from django.contrib import admin
from django.urls import include, path

from integrations.views import salla_webhook
from web.views.calculators import public_calculator
from web.views.dashboard import DashboardView
from web.views.health import healthz
from web.views.pages import LandingView, StyleguideView

urlpatterns = [
    path("healthz", healthz, name="healthz"),
    # Salla calls this server-to-server: no language prefix, no login (HMAC-signed).
    path("integrations/salla/webhook/", salla_webhook, name="salla_webhook"),
    # Language switch: the form POSTs to set_language, which redirects to the same
    # page under the new language prefix (/en/... <-> /ar/...).
    path("i18n/", include("django.conf.urls.i18n")),
]

# Pages (later tasks add more here).
urlpatterns += i18n_patterns(
    path("", LandingView.as_view(), name="landing"),
    # The public beginner profit calculator (no login, saves nothing).
    path("calculator/", public_calculator, name="calculator"),
    # Component gallery; answers 404 unless DEBUG is on.
    path("_styleguide/", StyleguideView.as_view(), name="styleguide"),
    # ADMIN_URL is a secret-ish path in production (see settings.require_admin_url).
    path(settings.ADMIN_URL, admin.site.urls),
    path("accounts/", include("allauth.urls")),
    # The seller dashboard: every listing with its profit and status.
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
    # Shop connections (Salla OAuth).
    path("integrations/", include("integrations.urls")),
    # Privacy page, data export and account deletion.
    path("", include("privacy.urls")),
    # Products, costs, listings and settings (web/urls.py).
    path("", include("web.urls")),
)
