"""Load the researched fee schedules (catalog/fees/*.json) into the database.

    python -m uv run python manage.py load_fees

Safe to run any number of times: each entry is matched on
(channel, category_code, fulfilment_method, effective_from) and updated in place, and its
fulfilment bands are replaced. This is a command, not a data migration, because fee tables
change often and we re-run it after each re-verification.
"""

import json
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.models import GAP_FIELDS, Channel, FeeSchedule, FulfilmentBand

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "fees"


def _decimal(value):
    """JSON gives us strings (or null); never go through float."""
    return None if value is None else Decimal(str(value))


class Command(BaseCommand):
    help = "Load/refresh the fee schedules from catalog/fees/*.json (idempotent)."

    def add_arguments(self, parser):
        parser.add_argument("--dir", default=str(DEFAULT_DIR), help="folder of channel JSON files")

    @transaction.atomic
    def handle(self, *args, **options):
        folder = Path(options["dir"])
        files = sorted(folder.glob("*.json"))
        if not files:
            raise CommandError(f"No JSON files in {folder}")
        total = 0
        for path in files:
            try:
                channel = Channel.objects.get(code=path.stem)
            except Channel.DoesNotExist:
                raise CommandError(f"{path.name}: no channel with code '{path.stem}'") from None
            for entry in json.loads(path.read_text(encoding="utf-8")):
                self._upsert(channel, entry)
                total += 1
        self.stdout.write(self.style.SUCCESS(f"Loaded {total} fee schedules."))

    def _upsert(self, channel, entry):
        unknown = set(entry.get("gaps", [])) - set(GAP_FIELDS)
        if unknown:
            raise CommandError(f"{channel.code}: unknown gap field(s) {sorted(unknown)}")
        schedule, _ = FeeSchedule.objects.update_or_create(
            channel=channel,
            category_code=entry.get("category_code", ""),
            fulfilment_method=entry.get("fulfilment_method", ""),
            effective_from=entry["effective_from"],
            defaults={
                "category_name_en": entry.get("category_name_en", ""),
                "category_name_ar": entry.get("category_name_ar", ""),
                "referral_pct": _decimal(entry.get("referral_pct")),
                "min_referral_fee": _decimal(entry.get("min_referral_fee", "0")),
                "fixed_fee": _decimal(entry.get("fixed_fee", "0")),
                # A missing payment_pct is unknown (None), never a silent known 0.
                "payment_pct": _decimal(entry.get("payment_pct")),
                "source_url": entry.get("source_url", ""),
                "verified_on": entry["verified_on"],
                "notes": entry.get("notes", ""),
                "complete": entry["complete"],
                "gaps": entry.get("gaps", []),
            },
        )
        schedule.bands.all().delete()  # bands are replaced, never merged
        for band in entry.get("bands", []):
            FulfilmentBand.objects.create(
                schedule=schedule,
                max_weight_g=band["max_weight_g"],
                max_longest_cm=_decimal(band["max_longest_cm"]),
                fee=_decimal(band["fee"]),
                # Optional price range (min exclusive, max inclusive); absent = open.
                min_price=_decimal(band.get("min_price")),
                max_price=_decimal(band.get("max_price")),
            )
