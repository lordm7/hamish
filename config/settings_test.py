"""Settings for the test suite only (pytest uses this via pyproject.toml).

Everything comes from the normal settings; we only add a test-only SECRET_KEY and the
test-only app `tests.scoping_app`, which holds small AccountOwned models for the
scoping tests.
Production never loads this file, so that app never reaches production.
"""

import os

# The real settings refuse to start with DEBUG off and no SECRET_KEY (pytest-django
# runs with DEBUG off). Tests sign nothing that matters, so give them a fixed test-only
# key unless the environment already sets one. Set BEFORE the settings are imported.
os.environ.setdefault("SECRET_KEY", "test-only-secret-key-not-for-production")

# pytest-django runs with DEBUG off, so production settings apply. Give the two
# required production values a test-only value too (a valid Fernet key, a non-default admin path).
os.environ.setdefault("ADMIN_URL", "test-admin/")
os.environ.setdefault("FIELD_ENCRYPTION_KEY", "Ek2pJX0Zr0uQ5mYVx3qI4c0sK8h7n1bGfT6wLzR9aUM=")
# Emails need a public address while DEBUG is off (require_site_url); a test-only one.
os.environ.setdefault("SITE_URL", "https://hamish.test")

from .settings import *  # noqa: E402, F403

# The test client speaks plain HTTP, and the static manifest only exists after
# collectstatic, so turn off the HTTPS redirect and use plain static storage in tests.
# (The production values themselves are tested in tests/test_production_settings.py.)
SECURE_SSL_REDIRECT = False
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

INSTALLED_APPS = [*INSTALLED_APPS, "tests.scoping_app"]  # noqa: F405

# Tests run with DEBUG off but have no real search provider: let every account use the
# fake one (as in development). Tests of the production rule set this back to False.
MARKET_FAKE_FOR_REAL_ACCOUNTS = True

# A developer's real Gemini key (in .env for the live check) must never reach the tests:
# pin the provider to the fake one, so the tests behave the same on every PC.
MARKET_PROVIDER = "fake"
GEMINI_API_KEY = ""

# A fast password hasher: the default PBKDF2 is deliberately slow and every test that
# creates a user would pay for it. Tests never need password strength.
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
