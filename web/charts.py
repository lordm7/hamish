"""The two dashboard charts, worked out in plain Python (no database, no chart library).

The template (partials/dashboard_charts.html) only draws what these functions return:

- margin_by_channel(): one bar per channel = the average margin of that channel's
  listings with COMPLETE figures. Listings shown as "at most" (unknown fees or no cost)
  are left out, like the "Average margin" tile, because an upper bound would make the
  average look better than it is.
- status_gauge(): the half-circle "profitable listings" gauge: one arc segment per
  status group (profitable, thin, loss, incomplete), as SVG path data.

Charts always describe the whole shop: the view passes every row, not the filtered ones.
Rows are catalog.services.DashboardRow (listing, breakdown, status, upper_bound).
"""

import math
from dataclasses import dataclass
from decimal import Decimal


@dataclass
class ChannelBar:
    """One bar of "Average margin by channel"."""

    name: str
    average: Decimal | None   # None: no listing on this channel has complete figures yet
    counted: int              # listings with complete figures (the ones averaged)
    total: int                # all listings on this channel
    height_pct: float         # bar height, as a percentage of the plot height
    top: bool = False         # the best channel (drawn in the stronger coral)


def _scale_top(values):
    """A round top for the y-axis: the next step above the largest value.

    Steps of 10 points up to 50 %, then 20, then 50, so there are at most about 5
    gridlines. Never below 10 %, so small margins still get a readable chart.
    """
    largest = max([10, *values])
    for step in (10, 20, 50):
        top = math.ceil(largest / step) * step
        if top <= step * 5:
            return top, step
    return math.ceil(largest / 100) * 100, 100


def margin_by_channel(rows, thin_margin_pct) -> dict:
    """Bars, gridlines and the thin-margin line for the bar chart.

    Returns {"bars": [ChannelBar], "gridlines": [{"value", "bottom_pct"}],
    "thin_line_pct": float, "thin_margin_pct": Decimal, "excluded": int}.
    Bars are sorted best average first; channels with no complete data come last.
    A negative average gets a zero-height bar (its value is still printed, in red).
    """
    channels = {}  # channel code -> {"name", "margins", "total"}
    for row in rows:
        channel = row.listing.channel
        entry = channels.setdefault(
            channel.code, {"name": channel.display_name, "margins": [], "total": 0})
        entry["total"] += 1
        if not row.upper_bound and row.breakdown.margin_pct is not None:
            entry["margins"].append(row.breakdown.margin_pct)

    averages = {
        code: (sum(e["margins"]) / len(e["margins"])).quantize(Decimal("0.01"))
        if e["margins"] else None
        for code, e in channels.items()
    }
    known = [float(a) for a in averages.values() if a is not None]
    top, step = _scale_top([*known, float(thin_margin_pct)])
    best = max(known) if known else None

    bars = []
    for code, entry in channels.items():
        average = averages[code]
        height = 0.0 if average is None else max(0.0, float(average)) / top * 100
        bars.append(ChannelBar(
            name=entry["name"], average=average, counted=len(entry["margins"]),
            total=entry["total"], height_pct=round(height, 2),
            top=average is not None and float(average) == best,
        ))
    # Best first; channels without an average last, then by name.
    bars.sort(key=lambda b: (b.average is None, -(b.average or 0), b.name.casefold()))

    return {
        "bars": bars,
        "gridlines": [{"value": v, "bottom_pct": v / top * 100}
                      for v in range(0, top + 1, step)],
        "thin_line_pct": round(min(float(thin_margin_pct), top) / top * 100, 2),
        "thin_margin_pct": thin_margin_pct,
        "excluded": sum(e["total"] - len(e["margins"]) for e in channels.values()),
    }


# The gauge's status groups, in drawing order (start of the arc to its end).
GAUGE_GROUPS = (
    ("ok", ("ok",)),
    ("thin", ("thin",)),
    ("loss", ("loss",)),
    ("incomplete", ("nocost", "unknown")),
)

# Geometry of the half circle in its SVG viewBox (0 0 240 132).
_CX, _CY, _R = 120, 120, 100
_GAP = 0.03  # radians left blank between two segments


def _point(angle):
    """A point on the arc. Angle pi = the start (left end), 0 = the end (right end)."""
    return f"{_CX + _R * math.cos(angle):.2f} {_CY - _R * math.sin(angle):.2f}"


def status_gauge(rows) -> dict:
    """Counts per status group and one SVG arc path per non-empty group.

    Returns {"total", "ok", "groups": [{"key", "count", "path"}], "track": path}.
    The arc runs from the left end (pi) to the right end (0); in Arabic the template
    mirrors the drawing so it starts on the right.
    """
    counts = {key: sum(1 for row in rows if row.status in statuses)
              for key, statuses in GAUGE_GROUPS}
    total = sum(counts.values())
    groups = []
    angle = math.pi
    for key, _statuses in GAUGE_GROUPS:
        count = counts[key]
        path = ""
        if count and total:
            sweep = math.pi * count / total
            # Leave a small gap between segments, but not at the two outer ends.
            start = angle - (_GAP / 2 if angle < math.pi else 0)
            end = angle - sweep
            end_drawn = end + (_GAP / 2 if end > 1e-9 else 0)
            if start > end_drawn:
                path = f"M {_point(start)} A {_R} {_R} 0 0 1 {_point(end_drawn)}"
            angle = end
        groups.append({"key": key, "count": count, "path": path})
    return {
        "total": total,
        "ok": counts["ok"],
        "groups": groups,
        "track": f"M {_point(math.pi)} A {_R} {_R} 0 0 1 {_point(0)}",
    }
