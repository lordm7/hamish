"""Settings for the test suite only (pytest uses this via pyproject.toml).

Everything comes from the normal settings; we only add the test-only app
`tests.scoping_app`, which holds small AccountOwned models for the scoping tests.
Production never loads this file, so that app never reaches production.
"""

from .settings import *  # noqa: F403

INSTALLED_APPS = [*INSTALLED_APPS, "tests.scoping_app"]  # noqa: F405
