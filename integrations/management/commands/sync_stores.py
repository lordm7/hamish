"""Refresh every active store connection: products, then orders.

    manage.py sync_stores [--account ID]

One broken connection never stops the others: its error is saved in `last_error` (which
the seller sees on the settings page) and the loop moves on.
"""

from django.core.management.base import BaseCommand

from integrations.models import DEMO_MERCHANT_PREFIX, StoreConnection
from integrations.salla.sync import sync_store


class Command(BaseCommand):
    help = "Sync products and orders for every active store connection."

    def add_arguments(self, parser):
        parser.add_argument("--account", type=int, help="Only this account id.")

    def handle(self, *args, account=None, **options):
        # A management command has no logged-in seller: it deliberately walks all
        # accounts, one connection at a time, each synced into its own account only.
        connections = StoreConnection.objects.unscoped().filter(
            status="active", provider="salla"
        ).exclude(merchant_id__startswith=DEMO_MERCHANT_PREFIX)  # demo: no real store
        if account is not None:
            connections = connections.filter(account_id=account)
        ok = failed = 0
        for connection in connections.select_related("account"):
            try:
                sync_store(connection)
                ok += 1
            except Exception as error:  # noqa: BLE001 - recorded, never raised
                failed += 1
                connection.refresh_from_db()
                connection.last_error = f"Sync failed: {error}"[:500]
                connection.save(update_fields=["last_error"])
        self.stdout.write(f"Synced {ok} connection(s), {failed} failed.")
