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
