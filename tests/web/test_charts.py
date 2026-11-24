"""The dashboard charts (web/charts.py): pure functions over dashboard rows."""

from decimal import Decimal
from types import SimpleNamespace

from web.charts import margin_by_channel, status_gauge


def row(code, margin, status="ok", upper_bound=False):
    """A stand-in for catalog.services.DashboardRow with only what the charts read."""
    channel = SimpleNamespace(code=code, display_name=code.title())
    return SimpleNamespace(
        listing=SimpleNamespace(channel=channel),
        breakdown=SimpleNamespace(margin_pct=None if margin is None else Decimal(margin)),
        status=status,
        upper_bound=upper_bound,
    )


def test_average_per_channel_uses_complete_rows_only():
    rows = [row("noon", "10"), row("noon", "20"), row("noon", "90", "nocost", upper_bound=True),
            row("salla", "40")]
    chart = margin_by_channel(rows, Decimal("10"))
    by_name = {bar.name: bar for bar in chart["bars"]}
    # The "at most" 90 % would flatter Noon: it is left out and counted as excluded.
    assert by_name["Noon"].average == Decimal("15.00")
    assert (by_name["Noon"].counted, by_name["Noon"].total) == (2, 3)
    assert chart["excluded"] == 1


def test_bars_best_first_and_scaled_to_a_round_top():
    chart = margin_by_channel([row("noon", "11.82"), row("salla", "42.13")], Decimal("10"))
    assert [bar.name for bar in chart["bars"]] == ["Salla", "Noon"]
    assert chart["bars"][0].top and not chart["bars"][1].top
    # Largest value 42.13 -> axis 0..50 in steps of 10.
    assert [line["value"] for line in chart["gridlines"]] == [0, 10, 20, 30, 40, 50]
    assert chart["bars"][0].height_pct == 84.26
    assert chart["thin_line_pct"] == 20.0


def test_negative_average_gets_no_bar_but_keeps_its_value():
    chart = margin_by_channel([row("noon", "-8")], Decimal("10"))
    bar = chart["bars"][0]
    assert bar.average == Decimal("-8.00")
    assert bar.height_pct == 0.0


def test_channel_without_complete_data_comes_last():
    rows = [row("other", "5", "unknown", upper_bound=True), row("noon", "12")]
    bars = margin_by_channel(rows, Decimal("10"))["bars"]
    assert [b.name for b in bars] == ["Noon", "Other"]
    assert bars[1].average is None and bars[1].height_pct == 0.0


def test_gauge_counts_status_groups():
    rows = [row("n", "20")] * 3 + [row("n", "5", "thin"), row("n", "-3", "loss"),
                                   row("n", None, "nocost", True), row("n", None, "unknown", True)]
    gauge = status_gauge(rows)
    counts = {g["key"]: g["count"] for g in gauge["groups"]}
    assert counts == {"ok": 3, "thin": 1, "loss": 1, "incomplete": 2}
    assert (gauge["ok"], gauge["total"]) == (3, 7)
    assert all(g["path"].startswith("M ") for g in gauge["groups"])


def test_gauge_skips_empty_groups_and_handles_no_rows():
    gauge = status_gauge([row("n", "20")])
    paths = {g["key"]: g["path"] for g in gauge["groups"]}
    assert paths["ok"] and not paths["thin"] and not paths["loss"]
    assert status_gauge([])["total"] == 0
