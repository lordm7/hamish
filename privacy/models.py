"""The only thing we keep after an account is deleted: an anonymous count.

DeletionLog is deliberately NOT account-owned and has no id, email, name or account
reference. It records that a deletion happened and how many rows of each kind went away,
so we can show the deletion works without keeping anything about the person.
"""

from django.db import models


class DeletionLog(models.Model):
    deleted_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=40, default="user_request")
    # e.g. {"catalog.product": 12, "users": 1}: model labels and row counts only.
    counts = models.JSONField(default=dict)

    def __str__(self):
        return f"Deletion on {self.deleted_at:%Y-%m-%d}"
