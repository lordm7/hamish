"""Django settings for Hamish.

Values come from environment variables (read with django-environ). A local `.env`
file is optional: if it exists it is loaded, otherwise the defaults below apply.
"""

from pathlib import Path

import environ
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent

# Hosts allowed when ALLOWED_HOSTS is not set. ("testserver", used by Django's test
# client, is added by pytest-django itself, so production never needs to allow it.)
ALLOWED_HOSTS_DEFAULT = ["localhost", "127.0.0.1"]

# Declare each variable's type and default here.
env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ALLOWED_HOSTS_DEFAULT),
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


DEBUG = env("DEBUG")
SECRET_KEY = require_secret_key(DEBUG, env("SECRET_KEY", default=DEV_SECRET_KEY))
ALLOWED_HOSTS = env("ALLOWED_HOSTS")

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
    "web",  # templates, static files and the `money` template filter
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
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
# "optional" in dev (no inbox needed), "mandatory" in production. Override with the env var.
ACCOUNT_EMAIL_VERIFICATION = env(
    "ACCOUNT_EMAIL_VERIFICATION", default="optional" if DEBUG else "mandatory"
)
LOGIN_URL = "account_login"
LOGIN_REDIRECT_URL = "dashboard"
# Dev prints emails to the console; production sets EMAIL_BACKEND (e.g. SMTP) in the env.
EMAIL_BACKEND = env(
    "EMAIL_BACKEND", default="django.core.mail.backends.console.EmailBackend"
)

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Internationalisation: Arabic + English, Saudi time zone.
LANGUAGE_CODE = "en"
LANGUAGES = [("ar", "العربية"), ("en", "English")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Asia/Riyadh"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Our static files live in web/static/ (found because "web" is an installed app):
# src/input.css (Tailwind source), dist/app.css (built, gitignored), vendor/htmx.min.js.
