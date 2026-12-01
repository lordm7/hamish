"""Django settings for Hamish.

Values come from environment variables (read with django-environ). A local `.env`
file is optional: if it exists it is loaded, otherwise the defaults below apply.
"""

from pathlib import Path

import environ
from cryptography.fernet import Fernet
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

# Hosts allowed when ALLOWED_HOSTS is not set. ("testserver", used by Django's test
# client, is added by pytest-django itself, so production never needs to allow it.)
ALLOWED_HOSTS_DEFAULT = ["localhost", "127.0.0.1"]

# Declare each variable's type and default here.
env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ALLOWED_HOSTS_DEFAULT),
    CSRF_TRUSTED_ORIGINS=(list, []),
)
# Load .env if present (never committed; see .env.example).
environ.Env.read_env(BASE_DIR / ".env")

# Dev-only fallback key, accepted only while DEBUG is on (see require_secret_key).
DEV_SECRET_KEY = "insecure-dev-key-change-me"
# Placeholder values that are never a real secret: the dev default and .env.example's.
PLACEHOLDER_SECRET_KEYS = {"", DEV_SECRET_KEY, "change-me"}


def require_secret_key(debug, key):
    """Return `key`, or refuse to start if DEBUG is off and the key is not a real secret.

    Django signs sessions, password-reset links and CSRF tokens with SECRET_KEY. A key
    that is public (it is in this file and in .env.example) would let anyone forge
    them, so with DEBUG off a missing or placeholder key stops the app at startup.
    """
    if not debug and key in PLACEHOLDER_SECRET_KEYS:
        raise ImproperlyConfigured(
            "SECRET_KEY is missing or a placeholder while DEBUG is off. Set a long random "
            "SECRET_KEY in the environment (or set DEBUG=true for local development)."
        )
    return key


DEFAULT_ADMIN_URL = "admin/"


def require_site_url(debug, url):
    """Return the site's public address, or refuse to start if DEBUG is off and it is
    missing or still points at this PC (emails would carry links nobody can open)."""
    if not debug and (not url or "localhost" in url or "127.0.0.1" in url):
        raise ImproperlyConfigured(
            "SITE_URL must be the site's public address while DEBUG is off, "
            "for example SITE_URL=https://hamish.onrender.com."
        )
    return url.rstrip("/")


def env_or_default(name, default):
    """A text setting from the environment; an EMPTY value counts as unset.

    GitHub Actions passes a secret that was never created as an empty string, and
    env(name, default=...) would return that "" instead of the default.
    """
    return env(name, default="") or default


def env_int_or_default(name, default):
    """Like env_or_default, for whole numbers: an empty value counts as unset."""
    value = env(name, default="")
    return int(value) if value.strip() else default


def require_admin_url(debug, path):
    """Return the admin path, or refuse to start if DEBUG is off and it is guessable.

    "/admin/" is the first place bots try, so in production the admin lives at a path
    only we know (ADMIN_URL, e.g. "ops-7f3/"). With DEBUG on the default is fine.
    """
    if not debug and path in ("", DEFAULT_ADMIN_URL):
        raise ImproperlyConfigured(
            "ADMIN_URL must be set to a non-default path (not 'admin/') while DEBUG is off, "
            "for example ADMIN_URL=ops-7f3/."
        )
    if not path.endswith("/"):
        raise ImproperlyConfigured("ADMIN_URL must end with a slash, for example 'ops-7f3/'.")
    return path


def require_encryption_key(debug, key):
    """Return `key`, or refuse to start if it is missing (DEBUG off) or not a Fernet key.

    FIELD_ENCRYPTION_KEY encrypts the shop-connection tokens stored in the database.
    A key that is given must always be valid; only an empty one is allowed, and only
    while DEBUG is on. Generate one with:
        python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    """
    if not key:
        if debug:
            return key
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY is required while DEBUG is off.")
    try:
        Fernet(key.encode())
    except ValueError as error:  # Fernet() raises ValueError for a malformed key
        raise ImproperlyConfigured(
            "FIELD_ENCRYPTION_KEY is not a valid Fernet key (32 url-safe base64 bytes)."
        ) from error
    return key


DEBUG = env("DEBUG")
SECRET_KEY = require_secret_key(DEBUG, env("SECRET_KEY", default=DEV_SECRET_KEY))
ALLOWED_HOSTS = env("ALLOWED_HOSTS")
# The admin's URL path (see require_admin_url). Used in config/urls.py.
ADMIN_URL = require_admin_url(DEBUG, env("ADMIN_URL", default=DEFAULT_ADMIN_URL))
# Encrypts stored shop tokens (used from the Salla connection onwards).
FIELD_ENCRYPTION_KEY = require_encryption_key(DEBUG, env("FIELD_ENCRYPTION_KEY", default=""))

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django_htmx",
    "allauth",
    "allauth.account",
    "accounts",
    "catalog",
    "market",  # market check: competitor offers and price alerts
    "integrations",  # shop connections (Salla) and synced orders
    "privacy",  # privacy page, data export, account deletion (PDPL)
    "web",  # templates, static files and the `money` template filter
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # WhiteNoise serves the collected static files from the app itself (no nginx needed).
    # The docs say: directly after SecurityMiddleware.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    # LocaleMiddleware picks the language from the URL prefix (/ar/, /en/).
    # It must come after SessionMiddleware and before CommonMiddleware.
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Sets request.account (the seller's Account or None). Needs request.user,
    # so it must come after AuthenticationMiddleware.
    "accounts.middleware.CurrentAccountMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django_htmx.middleware.HtmxMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "web" / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                # Gives templates LANGUAGE_CODE and LANGUAGE_BIDI (for lang/dir on <html>).
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                # The nav bell count (only for logged-in sellers).
                "market.context_processors.market_bell",
                # The app sidebar's Salla status (only for logged-in sellers, lazy).
                "web.context_processors.app_frame",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# DATABASE_URL example: postgres://user:password@host:5432/dbname
DATABASES = {
    "default": env.db(
        "DATABASE_URL", default="postgres://hamish:hamish@localhost:5432/hamish"
    )
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Login and signup (django-allauth) -------------------------------------------------
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]
# Sellers log in with email + password only (no usernames).
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*", "password2*"]
# Our sign-in form: allauth's, with "Remember me" worded like the rest of the app.
ACCOUNT_FORMS = {"login": "web.auth_forms.LoginForm"}
# "optional" in dev (no inbox needed), "mandatory" in production. Override with the env var.
ACCOUNT_EMAIL_VERIFICATION = env(
    "ACCOUNT_EMAIL_VERIFICATION", default="optional" if DEBUG else "mandatory"
)
LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "dashboard"
# EMAIL_URL picks the email backend and its settings in one value, e.g.
# smtp://user:password@smtp.example.com:587 (see the django-environ docs for options).
# The default prints emails to the console, which is what dev wants;
# production must set a real one (email verification is mandatory when DEBUG is off).
# An empty EMAIL_URL (an unset CI secret) also means the console default.
globals().update(env.email_url_config(env_or_default("EMAIL_URL", "consolemail://")))
# SMTP gives up after 10 s, so a blocked or slow mail server never freezes a web worker
# (gunicorn kills a request after 60 s, which the seller sees as a server error).
EMAIL_TIMEOUT = 10
# Brevo sends over HTTPS (its web API). Render's free plan blocks the SMTP ports, so this
# is how production sends email. When BREVO_API_KEY is set it wins over EMAIL_URL;
# leave it empty to go back to EMAIL_URL (e.g. Gmail SMTP on a paid plan, or Resend).
# Free tier: 300 emails a day. The sender (DEFAULT_FROM_EMAIL) must be verified in Brevo.
BREVO_API_KEY = env_or_default("BREVO_API_KEY", "")
if BREVO_API_KEY:
    EMAIL_BACKEND = "anymail.backends.brevo.EmailBackend"
    ANYMAIL = {"BREVO_API_KEY": BREVO_API_KEY, "REQUESTS_TIMEOUT": 10}
DEFAULT_FROM_EMAIL = env_or_default("DEFAULT_FROM_EMAIL", "Hamish <noreply@hamish.local>")

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internationalisation: Arabic + English, Saudi time zone.
LANGUAGE_CODE = "ar"
LANGUAGES = [("ar", "العربية"), ("en", "English")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Asia/Riyadh"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# WhiteNoise compresses collected files and gives them content-hashed names, so browsers
# can cache them forever. (Needs `collectstatic` first; the Docker build runs it.)
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}
# Our static files live in web/static/ (found because "web" is an installed app):
# src/input.css (Tailwind source), dist/app.css (built, gitignored), vendor/htmx.min.js.

# --- Public calculator rate limit (django-ratelimit) -----------------------------------
# POSTs per client IP, e.g. "30/m" = 30 per minute. See web/views/calculators.py.
CALCULATOR_RATE = env("CALCULATOR_RATE", default="30/m")
# Behind the host's proxy REMOTE_ADDR is the proxy itself, so read the client IP with
# our own function (it trusts only the entry the proxy added).
RATELIMIT_IP_META_KEY = "web.ratelimit.client_ip"

# --- Salla (OAuth, Custom Mode). Values come from the Salla Partners portal. ---
SALLA_CLIENT_ID = env("SALLA_CLIENT_ID", default="")
SALLA_CLIENT_SECRET = env("SALLA_CLIENT_SECRET", default="")
SALLA_WEBHOOK_SECRET = env("SALLA_WEBHOOK_SECRET", default="")
SALLA_REDIRECT_URI = env("SALLA_REDIRECT_URI", default="")

# --- Market check (competitor offer search) ---
# "fake" (no network) or "gemini". Without a Gemini key, real sellers get no market check
# when DEBUG is off; the fake provider is used only for demo accounts and in DEBUG.
MARKET_PROVIDER = env_or_default("MARKET_PROVIDER", "fake")
GEMINI_API_KEY = env("GEMINI_API_KEY", default="")
GEMINI_MODEL = env_or_default("GEMINI_MODEL", "gemini-2.5-flash")
# Searches per Riyadh day across ALL accounts (protects the free tier).
MARKET_SEARCH_DAILY_LIMIT = env_int_or_default("MARKET_SEARCH_DAILY_LIMIT", 20)
# Manual "check now" runs per account per day.
MARKET_MANUAL_PER_ACCOUNT_DAILY = env_int_or_default("MARKET_MANUAL_PER_ACCOUNT_DAILY", 3)
# May a REAL (non-demo) seller get the fake provider when no real one is configured?
# Only in development: in production the fake would write made-up offers into real
# sellers' accounts, so there the market check is simply off (provider_for -> None).
# Demo accounts always get the fake. config/settings_test.py turns this on for tests.
MARKET_FAKE_FOR_REAL_ACCOUNTS = DEBUG

# The site's public address, for absolute links in emails sent outside a request
# (the weekly market email). No trailing slash needed.
SITE_URL = require_site_url(DEBUG, env_or_default("SITE_URL", "http://localhost:8000"))

# --- Production hardening (only when DEBUG is off) -------------------------------------
# Check with: python manage.py check --deploy
if not DEBUG:
    # The host's proxy terminates HTTPS and tells us so in this header.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    # Host health checks call /healthz over plain HTTP; do not redirect them.
    SECURE_REDIRECT_EXEMPT = [r"^healthz$"]
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Tell browsers to use HTTPS only, for one year, on all subdomains.
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"
    # "Preload" is a permanent promise to browser vendors' lists that is hard to undo; we
    # decide that on purpose later, so silence the check that asks for it.
    SILENCED_SYSTEM_CHECKS = ["security.W021"]
else:
    SECURE_SSL_REDIRECT = False
    SECURE_HSTS_SECONDS = 0
    SESSION_COOKIE_SECURE = False
    CSRF_COOKIE_SECURE = False
# Origins allowed to POST forms, e.g. https://hamish.example (needed behind a proxy).
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")
