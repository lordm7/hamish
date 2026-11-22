"""A model field that keeps secrets (shop tokens) encrypted in the database.

Fernet (from the `cryptography` package) is authenticated symmetric encryption: the
database only ever holds the ciphertext, and a tampered value fails to decrypt.
The key is settings.FIELD_ENCRYPTION_KEY (validated at start-up in config/settings.py).
"""

from cryptography.fernet import Fernet
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import models


def _fernet():
    key = settings.FIELD_ENCRYPTION_KEY
    if not key:
        # Only reachable with DEBUG on and no key set; refuse rather than store plaintext.
        raise ImproperlyConfigured("FIELD_ENCRYPTION_KEY is not set; cannot encrypt tokens.")
    return Fernet(key.encode())


class EncryptedTextField(models.TextField):
    """Python side: plaintext str. Database side: the Fernet token (text)."""

    def get_prep_value(self, value):
        value = super().get_prep_value(value)
        if value is None or value == "":
            return value  # nothing to hide; keep empty values empty
        return _fernet().encrypt(value.encode()).decode()

    def from_db_value(self, value, expression, connection):
        if value is None or value == "":
            return value
        return _fernet().decrypt(value.encode()).decode()
