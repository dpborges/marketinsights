"""Actual vs. estimated EPS and revenue for one earnings report row (pure, no I/O).

For each metric: diff = actual - estimated; surprise = diff / |estimated| as a
ratio rounded half-up to 4 places (0.0525 = +5.25%), None when the estimate is
zero or either side is missing; status is beat, miss, meet or pending.
"""

import math
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

MetricStatus = Literal["beat", "miss", "meet", "pending"]
OverallStatus = Literal["doubleBeat", "doubleMiss", "split", "pending"]

SURPRISE_PLACES = Decimal("0.0001")
PENDING: MetricStatus = "pending"


def to_decimal(value: Any) -> Decimal | None:
    """Provider number as an exact Decimal (via str); None for missing or non-numeric values."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    try:
        result = Decimal(str(value))
    except InvalidOperation:
        return None
    return result if result.is_finite() else None


def evaluate_metric(
    actual: Decimal | None, estimated: Decimal | None
) -> tuple[Decimal | None, Decimal | None, MetricStatus]:
    """Return (diff, surprise, status) for one metric."""
    if actual is None or estimated is None:
        return None, None, PENDING
    diff = actual - estimated
    status: MetricStatus = "beat" if diff > 0 else "miss" if diff < 0 else "meet"
    surprise = (
        (diff / abs(estimated)).quantize(SURPRISE_PLACES, rounding=ROUND_HALF_UP)
        if estimated != 0
        else None
    )
    return diff, surprise, status


def overall_status(eps: MetricStatus, revenue: MetricStatus) -> OverallStatus:
    """Combine the EPS and revenue statuses."""
    if PENDING in (eps, revenue):
        return "pending"
    if eps == revenue == "beat":
        return "doubleBeat"
    if eps == revenue == "miss":
        return "doubleMiss"
    return "split"


def is_reported(row: dict[str, Any]) -> bool:
    """A report has happened once either actual is present."""
    return row.get("epsActual") is not None or row.get("revenueActual") is not None


def estimate_record(row: dict[str, Any]) -> dict[str, Any]:
    """One report row as actuals, estimates, diffs, surprises and statuses."""
    eps_actual = to_decimal(row.get("epsActual"))
    eps_estimated = to_decimal(row.get("epsEstimated"))
    revenue_actual = to_decimal(row.get("revenueActual"))
    revenue_estimated = to_decimal(row.get("revenueEstimated"))
    eps_diff, eps_surprise, eps_status = evaluate_metric(eps_actual, eps_estimated)
    revenue_diff, revenue_surprise, revenue_status = evaluate_metric(
        revenue_actual, revenue_estimated
    )
    return {
        "date": row.get("date"),
        "epsActual": eps_actual,
        "epsEstimated": eps_estimated,
        "epsDiff": eps_diff,
        "epsSurprise": eps_surprise,
        "epsStatus": eps_status,
        "revenueActual": revenue_actual,
        "revenueEstimated": revenue_estimated,
        "revenueDiff": revenue_diff,
        "revenueSurprise": revenue_surprise,
        "revenueStatus": revenue_status,
        "overallStatus": overall_status(eps_status, revenue_status),
        "lastUpdated": row.get("lastUpdated"),
    }


# ---------- surprise summary over quarter records (estimate_record output) ----------
PCT_PLACES = Decimal("0.01")
HUNDRED = Decimal(100)


def surprise_pct(actual: Decimal | None, estimated: Decimal | None) -> Decimal | None:
    """(actual - estimated) / |estimated| x 100, unrounded; None if missing or zero estimate."""
    if actual is None or estimated is None or estimated == 0:
        return None
    return (actual - estimated) / abs(estimated) * HUNDRED


def _round_pct(value: Decimal | None) -> Decimal | None:
    return None if value is None else value.quantize(PCT_PLACES, rounding=ROUND_HALF_UP)


def beat_streak(quarters: list[dict[str, Any]], actual_key: str, estimated_key: str) -> int:
    """Consecutive beats from the newest quarter: strictly actual > estimated.

    An in-line or missed quarter, or a missing actual/estimate, ends the streak.
    """
    streak = 0
    for quarter in quarters:
        actual, estimated = quarter.get(actual_key), quarter.get(estimated_key)
        if actual is None or estimated is None or not actual > estimated:
            break
        streak += 1
    return streak


def _average(values: list[Decimal | None]) -> Decimal | None:
    present = [value for value in values if value is not None]
    return sum(present, Decimal(0)) / len(present) if present else None


def surprise_summary(quarters: list[dict[str, Any]]) -> dict[str, Any]:
    """Surprise % (latest and average) and beat streaks for reported quarters, newest first.

    Percentages are Decimal, rounded half-up to 2 places only at output
    ("7.63" = +7.63%). A streak is capped when it spans every quarter evaluated,
    so the real streak may be longer.
    """
    eps = [surprise_pct(q.get("epsActual"), q.get("epsEstimated")) for q in quarters]
    revenue = [surprise_pct(q.get("revenueActual"), q.get("revenueEstimated")) for q in quarters]
    evaluated = len(quarters)
    eps_streak = beat_streak(quarters, "epsActual", "epsEstimated")
    revenue_streak = beat_streak(quarters, "revenueActual", "revenueEstimated")
    return {
        "quartersEvaluated": evaluated,
        "asOfDate": quarters[0].get("date") if quarters else None,
        "latestEpsSurprisePct": _round_pct(eps[0] if eps else None),
        "latestRevenueSurprisePct": _round_pct(revenue[0] if revenue else None),
        "averageEpsSurprisePct": _round_pct(_average(eps)),
        "averageRevenueSurprisePct": _round_pct(_average(revenue)),
        "consecutiveEpsBeats": eps_streak,
        "epsBeatStreakCapped": evaluated > 0 and eps_streak == evaluated,
        "consecutiveRevenueBeats": revenue_streak,
        "revenueBeatStreakCapped": evaluated > 0 and revenue_streak == evaluated,
    }
