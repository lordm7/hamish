"""The daily market-check job (scheduled by .github/workflows/market-checks.yml).

    manage.py run_market_checks [--limit N] [--account ID] [--summaries]

Checks the products that are due (market.selection.weekly_queue), at most --limit of
them (default: the searches left in today's shared budget). It stops as soon as a check
comes back "skipped_budget": the budget is spent, so the rest would be skipped too.
One failing product never stops the others (like sync_stores).
With --summaries it then sends the weekly summary emails (Sundays, with --limit 0).
"""

from django.core.management.base import BaseCommand
from django.utils import timezone

from market.budget import remaining_today
from market.emails import send_weekly_summaries
from market.selection import weekly_queue
from market.services import run_check


class Command(BaseCommand):
    help = "Run the weekly market check for the products that are due."

    def add_arguments(self, parser):
        parser.add_argument(
            "--limit", type=int, default=None,
            help="Check at most this many products (default: searches left today).",
        )
        parser.add_argument("--account", type=int, help="Only this account id.")
        parser.add_argument(
            "--summaries", action="store_true",
            help="Send the weekly summary emails after checking.",
        )

    def handle(self, *args, limit=None, account=None, summaries=False, **options):
        today = timezone.localdate()
        if limit is None:
            limit = remaining_today()
        checked = failed = skipped = 0
        for product in weekly_queue(today, limit, account_id=account):
            try:
                check = run_check(product, "weekly")
            except Exception as error:  # noqa: BLE001 - one product never stops the others
                failed += 1
                # Ids and the error type only: no product names or seller data in logs.
                self.stderr.write(f"Product {product.pk} (account {product.account_id}): "
                                  f"{type(error).__name__}")
                continue
            if check.status == "skipped_budget":
                skipped += 1
                break  # the shared daily budget is used up: stop for today
            if check.status == "failed":
                failed += 1
            else:
                checked += 1
        self.stdout.write(
            f"Checked {checked} product(s), {failed} failed, {skipped} skipped (budget)."
        )

        if summaries:
            sent = send_weekly_summaries(today)
            self.stdout.write(f"Sent {sent} weekly summary email(s).")
