"""The researched fee files (catalog/fees/*.json) and the load_fees command.

Rule of the project: every fee number a seller sees comes from an official source,
with a link and a verified date. These tests guard that rule for the data files.
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.management import call_command

from catalog.models import Channel, FeeSchedule, FulfilmentBand

FEES_DIR = Path(__file__).resolve().parents[2] / "catalog" / "fees"
# Channels without a source URL: physical has no platform fees, and "other" has no fee table.
NO_SOURCE_CHANNELS = {"physical", "other"}
CHANNEL_FILES = ["amazon_sa", "noon", "salla", "zid", "shopify", "physical", "other"]


def all_entries():
    """Every (channel_code, entry) pair from every JSON file."""
    pairs = []
    for path in sorted(FEES_DIR.glob("*.json")):
        for entry in json.loads(path.read_text(encoding="utf-8")):
            pairs.append((path.stem, entry))
    return pairs


def test_one_file_per_channel():
    assert sorted(p.stem for p in FEES_DIR.glob("*.json")) == sorted(CHANNEL_FILES)


def test_every_fee_entry_has_source_and_date():
    assert all_entries()
    for code, entry in all_entries():
        label = f"{code}/{entry.get('category_code', '')}/{entry.get('fulfilment_method', '')}"
        date.fromisoformat(entry["verified_on"])  # raises if missing or not ISO
        date.fromisoformat(entry["effective_from"])
        if code in NO_SOURCE_CHANNELS:
            assert entry.get("source_url", "") == "", label
            # physical: no platform at all; other: no fee table, the seller enters fees.
            expected = "No platform fees" if code == "physical" else "no fee table"
            assert expected in entry["notes"], label
        else:
            assert entry["source_url"].startswith("https://"), label
            assert entry["notes"].strip(), label  # the line the value came from


def test_percentages_are_fractions():
    for code, entry in all_entries():
        for field in ("referral_pct", "payment_pct"):
            value = entry.get(field)
            if value is None:  # null = unknown (allowed for both)
                continue
            assert 0 <= Decimal(str(value)) < 1, f"{code} {field}={value}"


# Incomplete rows that declare NO gaps on purpose: noon marks them "Some exceptions
# apply" and we have their rates, but not the exceptions. A seller's override cannot
# make them complete, because we cannot tell what is missing (see SOURCES.md).
NON_FILLABLE = {("noon", code) for code in (
    "apparel_footwear", "televisions", "laptops_desktops", "headphones", "ar_vr",
    "vg_consoles", "stationery_office",
)}
GAP_FIELDS = {"referral", "payment", "fixed"}


def test_every_incomplete_row_declares_gaps_or_is_a_known_exception():
    for code, entry in all_entries():
        label = (code, entry.get("category_code", ""))
        gaps = entry["gaps"]  # every row states it, even if empty
        assert set(gaps) <= GAP_FIELDS, label
        assert len(gaps) == len(set(gaps)), label
        if entry["complete"]:
            assert gaps == [], label
        elif not gaps:
            assert label in NON_FILLABLE, label
        # A null rate is always a declared gap (never a silent "known").
        for field in ("referral", "payment"):
            if entry.get(f"{field}_pct") is None:
                assert field in gaps, (label, field)


def test_own_store_gaps():
    gaps = {code: e["gaps"] for code, e in all_entries() if code in {"salla", "zid", "shopify"}}
    assert gaps == {"salla": ["payment"], "shopify": ["referral", "payment"],
                    "zid": ["referral", "payment", "fixed"]}


@pytest.mark.django_db
def test_load_fees_stores_gaps_and_refuses_unknown_names(tmp_path):
    from django.core.management.base import CommandError

    call_command("load_fees")
    zid = FeeSchedule.objects.get(channel__code="zid")
    assert zid.gaps == ["referral", "payment", "fixed"]
    entry = {"effective_from": "2026-01-01", "verified_on": "2026-11-21",
             "source_url": "https://example.com", "notes": "x", "complete": False,
             "gaps": ["shipping"]}
    (tmp_path / "zid.json").write_text(json.dumps([entry]), encoding="utf-8")
    with pytest.raises(CommandError, match="unknown gap"):
        call_command("load_fees", dir=str(tmp_path))


def test_complete_entries_have_a_referral_rate():
    for code, entry in all_entries():
        if entry["complete"]:
            assert entry.get("referral_pct") is not None, f"{code}/{entry.get('category_code')}"


@pytest.mark.django_db
def test_load_fees_is_idempotent():
    call_command("load_fees")
    count, bands = FeeSchedule.objects.count(), FulfilmentBand.objects.count()
    assert count == len(all_entries())
    call_command("load_fees")
    assert FeeSchedule.objects.count() == count
    assert FulfilmentBand.objects.count() == bands


@pytest.mark.django_db
def test_load_fees_replaces_bands_and_updates_values(tmp_path):
    entry = {
        "category_code": "", "fulfilment_method": "fba", "effective_from": "2026-01-01",
        "referral_pct": "0.10", "source_url": "https://example.com/fees",
        "verified_on": "2026-11-21", "notes": "test", "complete": True,
        "bands": [{"max_weight_g": 500, "max_longest_cm": "30", "fee": "8"}],
    }
    path = tmp_path / "amazon_sa.json"
    path.write_text(json.dumps([entry]), encoding="utf-8")
    call_command("load_fees", dir=str(tmp_path))

    entry["referral_pct"] = "0.12"
    entry["bands"] = [{"max_weight_g": 1000, "max_longest_cm": "40", "fee": "9"}]
    path.write_text(json.dumps([entry]), encoding="utf-8")
    call_command("load_fees", dir=str(tmp_path))

    schedule = FeeSchedule.objects.get(channel=Channel.objects.get(code="amazon_sa"))
    assert schedule.referral_pct == Decimal("0.12")
    assert [(b.max_weight_g, b.fee) for b in schedule.bands.all()] == [(1000, Decimal("9"))]


# --- unknown payment fees must never be shown as a verified table value -----------------


def test_unknown_payment_pct_is_allowed_in_data_and_used_for_own_stores():
    nulls = {code for code, e in all_entries() if e.get("payment_pct") is None}
    assert {"salla", "zid", "shopify"} <= nulls
    assert not nulls & {"amazon_sa", "noon", "physical", "other"}


def test_exception_rows_on_noon_are_incomplete():
    noon_entries = [e for code, e in all_entries() if code == "noon"]
    flagged = [e for e in noon_entries if "some exceptions apply" in e["notes"].lower()]
    assert len(flagged) >= 10
    assert all(not e["complete"] for e in flagged)


@pytest.mark.django_db
def test_null_payment_pct_resolves_as_unknown_with_fees_incomplete(two_accounts):
    from catalog.services import listing_breakdown
    from tests.factories import make_listing, make_product, make_schedule

    make_schedule("shopify", referral_pct=Decimal("0"), payment_pct=None, complete=True)
    account, _ = two_accounts
    product = make_product(account)
    b = listing_breakdown(make_listing(product, channel_code="shopify"), on=date(2026, 11, 21))
    assert b.fee_sources["payment"] == "unknown"
    assert "fees_incomplete" in b.warnings
    assert b.payment_fee == Decimal("0.00")


@pytest.mark.django_db
def test_loaded_salla_data_resolves_payment_as_unknown_and_seller_override_wins(two_accounts):
    from catalog.models import AccountFeeOverride
    from catalog.services import resolve_fees
    from pricing.engine import _fee_sources

    call_command("load_fees")
    salla = Channel.objects.get(code="salla")
    on = date(2026, 11, 21)
    rule, _ = resolve_fees(None, salla, "", "", on)
    assert rule.payment_pct is None
    assert rule.sources["payment"] == "unknown"
    assert _fee_sources(rule, "none")["payment"] == "unknown"

    account, _ = two_accounts
    AccountFeeOverride.objects.create(account=account, channel=salla, payment_pct=Decimal("0.02"))
    rule, _ = resolve_fees(account, salla, "", "", on)
    assert rule.payment_pct == Decimal("0.02")
    assert rule.sources["payment"] == "seller"


@pytest.mark.django_db
def test_load_fees_missing_payment_pct_means_unknown(tmp_path):
    """A JSON row without payment_pct is unknown (None), never a silent known 0."""
    entry = {"effective_from": "2026-01-01", "referral_pct": "0.10",
             "source_url": "https://example.com/fees", "verified_on": "2026-11-21",
             "notes": "test", "complete": False, "gaps": ["payment"]}
    (tmp_path / "amazon_sa.json").write_text(json.dumps([entry]), encoding="utf-8")
    call_command("load_fees", dir=str(tmp_path), verbosity=0)
    assert FeeSchedule.objects.get(channel__code="amazon_sa").payment_pct is None


def test_other_channel_declares_its_fees_as_gaps():
    """No fee table for "other" marketplaces: every fee is a gap the seller fills in."""
    [entry] = [e for code, e in all_entries() if code == "other"]
    assert entry["complete"] is False
    assert sorted(entry["gaps"]) == ["fixed", "payment", "referral"]
    assert "Settings" in entry["notes"]


def test_loaded_bands_have_source_and_date():
    """Any fulfilment band in the JSON needs a source URL and verified date on its row, and a
    sane price range (min below max)."""
    for code, entry in all_entries():
        for band in entry.get("bands", []):
            assert entry.get("source_url", "").startswith("https://"), code
            assert entry.get("verified_on"), code
            low, high = band.get("min_price"), band.get("max_price")
            if low is not None and high is not None:
                assert Decimal(str(low)) < Decimal(str(high)), code


@pytest.mark.django_db
def test_load_fees_reads_band_price_range(tmp_path):
    """EXAMPLE values (not real fees): the price range of a band is stored; blank = open."""
    entry = {
        "fulfilment_method": "fba", "effective_from": "2026-01-01", "referral_pct": "0.10",
        "source_url": "https://example.com/fees", "verified_on": "2026-11-21",
        "notes": "test", "complete": True,
        "bands": [
            {"max_weight_g": 500, "max_longest_cm": "30", "fee": "5", "max_price": "25"},
            {"max_weight_g": 500, "max_longest_cm": "30", "fee": "7", "min_price": "25"},
        ],
    }
    (tmp_path / "amazon_sa.json").write_text(json.dumps([entry]), encoding="utf-8")
    call_command("load_fees", dir=str(tmp_path))
    low, high = FulfilmentBand.objects.order_by("fee")
    assert (low.min_price, low.max_price) == (None, Decimal("25.00"))
    assert (high.min_price, high.max_price) == (Decimal("25.00"), None)
