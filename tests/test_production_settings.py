"""Production hardening in config/settings.py (everything that applies when DEBUG is off).

The real settings module is read once at startup, so to see how it behaves with another
environment we run the file again with `runpy` in a patched environment. runpy returns the
settings as a dict and leaves the module Django already loaded untouched.
"""

import runpy
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

from config.settings import require_admin_url, require_encryption_key

SETTINGS_FILE = Path(__file__).resolve().parent.parent / "config" / "settings.py"
PRODUCTION_ENV = {
    "DEBUG": "false",
    "SECRET_KEY": "x" * 60,
    "ADMIN_URL": "ops-7f3/",
    "ALLOWED_HOSTS": "example.com",
    "FIELD_ENCRYPTION_KEY": Fernet.generate_key().decode(),
    "CSRF_TRUSTED_ORIGINS": "https://example.com",
    "SITE_URL": "https://example.com",
}


def load_settings(monkeypatch, **overrides):
    """Run config/settings.py with PRODUCTION_ENV (plus overrides) and return its values."""
    for name, value in {**PRODUCTION_ENV, **overrides}.items():
        monkeypatch.setenv(name, value)
    return runpy.run_path(str(SETTINGS_FILE))


def test_secure_settings_when_not_debug(monkeypatch):
    s = load_settings(monkeypatch)
    assert s["SECURE_PROXY_SSL_HEADER"] == ("HTTP_X_FORWARDED_PROTO", "https")
    assert s["SESSION_COOKIE_SECURE"] is True
    assert s["CSRF_COOKIE_SECURE"] is True
    assert s["SECURE_SSL_REDIRECT"] is True
    assert s["SECURE_HSTS_SECONDS"] == 31536000
    assert s["SECURE_HSTS_INCLUDE_SUBDOMAINS"] is True
    assert s["SECURE_CONTENT_TYPE_NOSNIFF"] is True
    assert s["X_FRAME_OPTIONS"] == "DENY"
    assert s["CSRF_TRUSTED_ORIGINS"] == ["https://example.com"]
    assert s["ADMIN_URL"] == "ops-7f3/"


def test_https_settings_are_off_in_debug(monkeypatch):
    s = load_settings(monkeypatch, DEBUG="true", ADMIN_URL="admin/")
    assert s["SECURE_SSL_REDIRECT"] is False
    assert s["SESSION_COOKIE_SECURE"] is False
    assert s["SECURE_HSTS_SECONDS"] == 0
    assert s["ADMIN_URL"] == "admin/"  # the default is fine for local development


def test_healthz_is_exempt_from_the_https_redirect(monkeypatch):
    """Host health checks call the app over plain HTTP; they must not be redirected."""
    s = load_settings(monkeypatch)
    assert s["SECURE_REDIRECT_EXEMPT"] == [r"^healthz$"]


def test_whitenoise_in_middleware_after_security(monkeypatch):
    s = load_settings(monkeypatch)
    middleware = s["MIDDLEWARE"]
    security = middleware.index("django.middleware.security.SecurityMiddleware")
    assert middleware.index("whitenoise.middleware.WhiteNoiseMiddleware") == security + 1
    storage = s["STORAGES"]["staticfiles"]["BACKEND"]
    assert storage == "whitenoise.storage.CompressedManifestStaticFilesStorage"


def test_email_comes_from_email_url(monkeypatch):
    s = load_settings(monkeypatch, EMAIL_URL="smtp://user:pw@smtp.example.com:587")
    assert s["EMAIL_BACKEND"] == "django.core.mail.backends.smtp.EmailBackend"
    assert s["EMAIL_HOST"] == "smtp.example.com"


def test_calculator_rate_default_and_override(monkeypatch):
    monkeypatch.delenv("CALCULATOR_RATE", raising=False)
    assert load_settings(monkeypatch)["CALCULATOR_RATE"] == "30/m"
    assert load_settings(monkeypatch, CALCULATOR_RATE="5/m")["CALCULATOR_RATE"] == "5/m"


@pytest.mark.parametrize("path", ["", "admin/"])
def test_require_admin_url_refuses_default_when_not_debug(path):
    with pytest.raises(ImproperlyConfigured, match="ADMIN_URL"):
        require_admin_url(False, path)


def test_require_admin_url_accepts_custom_path_and_debug_default():
    assert require_admin_url(False, "ops-7f3/") == "ops-7f3/"
    assert require_admin_url(True, "admin/") == "admin/"


def test_require_admin_url_needs_a_trailing_slash():
    with pytest.raises(ImproperlyConfigured, match="end with"):
        require_admin_url(False, "ops-7f3")


def test_production_refuses_a_missing_or_invalid_encryption_key():
    with pytest.raises(ImproperlyConfigured, match="FIELD_ENCRYPTION_KEY"):
        require_encryption_key(False, "")
    with pytest.raises(ImproperlyConfigured, match="FIELD_ENCRYPTION_KEY"):
        require_encryption_key(False, "not-a-fernet-key")


def test_encryption_key_accepts_a_fernet_key_and_debug_may_omit_it():
    key = Fernet.generate_key().decode()
    assert require_encryption_key(False, key) == key
    assert require_encryption_key(True, "") == ""
    with pytest.raises(ImproperlyConfigured):  # a key that is given must be valid, even in DEBUG
        require_encryption_key(True, "garbage")


def test_settings_refuse_to_start_with_the_default_admin_url(monkeypatch):
    with pytest.raises(ImproperlyConfigured, match="ADMIN_URL"):
        load_settings(monkeypatch, ADMIN_URL="admin/")


@pytest.mark.parametrize("url", ["", "http://localhost:8000", "http://127.0.0.1:8000"])
def test_site_url_must_be_public_when_not_debug(monkeypatch, url):
    """Emails carry SITE_URL links: a missing or local address would be useless."""
    with pytest.raises(ImproperlyConfigured, match="SITE_URL"):
        load_settings(monkeypatch, SITE_URL=url)


def test_site_url_default_in_debug(monkeypatch):
    s = load_settings(monkeypatch, DEBUG="true", SITE_URL="")
    assert s["SITE_URL"] == "http://localhost:8000"
    assert load_settings(monkeypatch, SITE_URL="https://x.example/")["SITE_URL"] == (
        "https://x.example")


def test_empty_env_values_mean_the_default(monkeypatch):
    """An unset GitHub secret arrives as "": treat it as unset, not as the value."""
    s = load_settings(monkeypatch, EMAIL_URL="", DEFAULT_FROM_EMAIL="", MARKET_PROVIDER="",
                      GEMINI_MODEL="")
    assert s["EMAIL_BACKEND"] == "django.core.mail.backends.console.EmailBackend"
    assert s["DEFAULT_FROM_EMAIL"] == "Hamish <noreply@hamish.local>"
    assert s["MARKET_PROVIDER"] == "fake"
    assert s["GEMINI_MODEL"] == "gemini-2.5-flash"


def test_fake_provider_for_real_sellers_only_in_debug(monkeypatch):
    assert load_settings(monkeypatch)["MARKET_FAKE_FOR_REAL_ACCOUNTS"] is False
    s = load_settings(monkeypatch, DEBUG="true", ADMIN_URL="admin/")
    assert s["MARKET_FAKE_FOR_REAL_ACCOUNTS"] is True


# --- Email: Brevo's web API when BREVO_API_KEY is set, else EMAIL_URL ------------------------
# Render's free plan blocks outgoing SMTP ports (25/465/587), so production sends through
# Brevo over HTTPS. Switching provider must stay a settings change (no code change).


def test_brevo_key_selects_the_brevo_api_backend(monkeypatch):
    s = load_settings(monkeypatch, BREVO_API_KEY="xkeysib-test", EMAIL_URL="")
    assert s["EMAIL_BACKEND"] == "anymail.backends.brevo.EmailBackend"
    assert s["ANYMAIL"]["BREVO_API_KEY"] == "xkeysib-test"
    # A slow email service must never hold a web worker until gunicorn kills it.
    assert s["ANYMAIL"]["REQUESTS_TIMEOUT"] == 10


def test_brevo_key_wins_over_email_url(monkeypatch):
    s = load_settings(monkeypatch, BREVO_API_KEY="xkeysib-test",
                      EMAIL_URL="smtp+tls://a%40b.com:pw@smtp.gmail.com:587")
    assert s["EMAIL_BACKEND"] == "anymail.backends.brevo.EmailBackend"


def test_without_brevo_key_email_url_is_used_with_a_timeout(monkeypatch):
    s = load_settings(monkeypatch, BREVO_API_KEY="",
                      EMAIL_URL="smtp+tls://a%40b.com:pw@smtp.gmail.com:587")
    assert s["EMAIL_BACKEND"] == "django.core.mail.backends.smtp.EmailBackend"
    assert s["EMAIL_HOST"] == "smtp.gmail.com"
    assert s["EMAIL_TIMEOUT"] == 10  # SMTP gives up after 10 s instead of hanging


def test_no_email_settings_prints_to_the_console(monkeypatch):
    s = load_settings(monkeypatch, BREVO_API_KEY="", EMAIL_URL="")
    assert s["EMAIL_BACKEND"] == "django.core.mail.backends.console.EmailBackend"
