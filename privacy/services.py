"""Data export and account deletion (PDPL: access and erasure rights).

export_account(account) -> bytes
    A ZIP with account.json, one JSON file per account-owned model (every row, found
    with for_account) and a README.txt. Never contains tokens or the password hash.

delete_account(account, user) -> None
    Hard-deletes everything of one account in one transaction and writes an anonymous
    DeletionLog. Salla's documentation we rely on has no token-revoke endpoint, so there
    is no remote call: the tokens are erased from our database with the rows, and the
    seller can also remove the app inside Salla.
"""

import io
import json
import zipfile
from collections import Counter

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.utils import timezone

from accounts.models import Account, AccountOwned, Membership
from privacy.models import DeletionLog

# Credentials are never exported (the seller already holds them, and a leaked export
# must not leak access to a store).
EXCLUDED_FIELDS = {"access_token", "refresh_token"}

README = """Hamish data export
Exported on: {date}

account.json         your account, the logins that belong to it and their roles.
<app>.<model>.json   one file per kind of data (products, costs, listings, ...).
                     Each file is a list with one entry per row.

Not included on purpose: your password (we only keep a one-way hash) and the access
tokens of your connected stores. Hamish never stores your shop customers' personal data.
"""


def owned_models():
    """Every model that inherits AccountOwned, found automatically so a new one is never
    forgotten by the export or the deletion."""
    return sorted(
        (model for model in apps.get_models() if issubclass(model, AccountOwned)),
        key=lambda model: model._meta.label,
    )


def _dumps(data):
    return json.dumps(data, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2)


def _rows(model, account):
    names = [f.attname for f in model._meta.concrete_fields if f.name not in EXCLUDED_FIELDS]
    return list(model.objects.for_account(account).order_by("pk").values(*names))


def export_account(account) -> bytes:
    users = get_user_model().objects.filter(membership__account=account)
    account_data = {
        "name": account.name,
        "vat_registered": account.vat_registered,
        "target_margin_pct": account.target_margin_pct,
        "thin_margin_pct": account.thin_margin_pct,
        "created_at": account.created_at,
        "users": [
            {"email": user.email, "date_joined": user.date_joined,
             "role": user.membership.role}
            for user in users.select_related("membership")
        ],
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("account.json", _dumps(account_data))
        for model in owned_models():
            archive.writestr(f"{model._meta.label_lower}.json", _dumps(_rows(model, account)))
        archive.writestr("README.txt", README.format(date=timezone.localdate().isoformat()))
    return buffer.getvalue()


def _session_keys_of(user_ids):
    """Keys of the stored sessions that belong to these users (sessions are encoded)."""
    wanted = {str(pk) for pk in user_ids}
    return [
        session.session_key
        for session in Session.objects.filter(expire_date__gt=timezone.now())
        if session.get_decoded().get("_auth_user_id") in wanted
    ]


@transaction.atomic
def delete_account(account, user) -> None:
    """Erase `account` and every login that belongs to it. `user` is the requesting owner
    (always one of the account's members). Nothing personal survives, not even in the log."""
    user_ids = set(Membership.objects.filter(account=account).values_list("user_id", flat=True))
    user_ids.add(user.pk)
    counts = Counter()
    for model in owned_models():
        counts[model._meta.label_lower] = model.objects.for_account(account).count()
    counts["users"] = len(user_ids)

    Session.objects.filter(session_key__in=_session_keys_of(user_ids)).delete()
    # Deleting the account cascades to every owned row (tokens included) and memberships.
    # Deleting the users cascades to their allauth email addresses and confirmations.
    Account.objects.filter(pk=account.pk).delete()
    get_user_model().objects.filter(pk__in=user_ids).delete()

    DeletionLog.objects.create(reason="user_request", counts=dict(counts))
