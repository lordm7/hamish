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

from .settings import *  # noqa: E402, F403

INSTALLED_APPS = [*INSTALLED_APPS, "tests.scoping_app"]  # noqa: F405
