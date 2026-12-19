"""Year-over-year growth score from quarterly income-statement growth rows.

Pure and synchronous. Rows are FMP `income-statement-growth` quarters, newest
first; each growth value is a quarter-over-quarter rate (0.05 = +5%).

Every rolling window of four consecutive quarters (rows[i:i+4]) is chained into
a YoY rate per key field, banded to a 1-10 score, and combined with fixed field
weights into that window's base score. The window scores are averaged with
linear recency weights (with N windows: newest N, next N-1, ... oldest 1), so a
longer history steadies the score while recent quarters count most. Revenue
acceleration (latest YoY versus the prior quarter's) then moves the average by
+/-1. The final score is labeled with the GROWTH_BANDS name for its rounded value.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

KEY_FIELDS = (
    "growthRevenue",
    "growthGrossProfit",
    "growthOperatingIncome",
    "growthEBITDA",
    "growthNetIncome",
    "growthEPSDiluted",
    "growthGrossProfitRatio",
)

WEIGHTS = {
    "growthRevenue": 0.30,
    "growthEPSDiluted": 0.20,
    "growthOperatingIncome": 0.15,
    "growthGrossProfit": 0.10,
    "growthEBITDA": 0.10,
    "growthGrossProfitRatio": 0.10,
    "growthNetIncome": 0.05,
}

# (minimum YoY growth, score, label), checked top-down
GROWTH_BANDS: tuple[tuple[float, int, str], ...] = (
    (0.40, 10, "Hypergrowth"),
    (0.25, 9, "Strong"),
    (0.15, 8, "Strong"),
    (0.10, 7, "Double-digit"),
    (0.07, 6, "High single-digit"),
    (0.04, 5, "Mid single-digit"),
    (0.01, 4, "Low single-digit"),
    (-0.01, 3, "Flat"),
    (-0.10, 2, "Declining"),
    (-math.inf, 1, "Contracting"),
)

# Relative change in gross margin, year over year
MARGIN_BANDS: tuple[tuple[float, int, str], ...] = (
    (0.05, 10, "Strong expansion"),
    (0.02, 8, "Expanding"),
    (0.005, 6, "Slightly expanding"),
    (-0.005, 5, "Stable"),
    (-0.02, 4, "Slightly contracting"),
    (-0.05, 2, "Contracting"),
    (-math.inf, 1, "Sharp contraction"),
)

ACCEL_THRESHOLD = 0.03  # 3 percentage points of revenue growth
QUARTERS_PER_YEAR = 4

_SCORE_LABELS = {score: label for _, score, label in GROWTH_BANDS}


@dataclass(frozen=True)
class GrowthScore:
    score: float | None  # 1-10, one decimal
    band: str | None  # GROWTH_BANDS label for the rounded score
    trend: str  # Accelerating, Decelerating, Steady or Unknown


def _rate(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    rate = float(value)
    return rate if math.isfinite(rate) else None


def yoy(rows: Sequence[Mapping[str, Any]], field: str, start: int = 0) -> float | None:
    """Chain 4 quarter-over-quarter rates into a YoY rate. None if unreliable."""
    window = rows[start : start + QUARTERS_PER_YEAR]
    if len(window) < QUARTERS_PER_YEAR:
        return None
    total = 1.0
    for row in window:
        growth = _rate(row.get(field))
        if growth is None or growth <= -1:  # missing, or value hit zero or went negative
            return None
        total *= 1 + growth
    return total - 1


def band(value: float, bands: Sequence[tuple[float, int, str]]) -> tuple[int, str]:
    for floor, score, label in bands:
        if value >= floor:
            return score, label
    raise ValueError("value is below every band")  # unreachable: last floor is -inf


def score_label(score: float | None) -> str | None:
    """GROWTH_BANDS label for a 1-10 score rounded half up, e.g. 6.4 -> High single-digit."""
    if score is None:
        return None
    return _SCORE_LABELS[max(1, min(10, math.floor(score + 0.5)))]


def window_score(rows: Sequence[Mapping[str, Any]], start: int = 0) -> float | None:
    """Weighted band score for the 4-quarter window at `start`; None if no field is usable."""
    weighted, weight_used = 0.0, 0.0
    for field in KEY_FIELDS:
        growth = yoy(rows, field, start)
        if growth is None:
            continue
        bands = MARGIN_BANDS if field == "growthGrossProfitRatio" else GROWTH_BANDS
        score, _ = band(growth, bands)
        weighted += score * WEIGHTS[field]
        weight_used += WEIGHTS[field]
    return weighted / weight_used if weight_used else None


def score_growth(rows: Sequence[Mapping[str, Any]]) -> GrowthScore:
    """Score quarterly growth rows (newest first) over every rolling 4-quarter window."""
    windows = max(0, len(rows) - QUARTERS_PER_YEAR + 1)
    weighted, weight_used = 0.0, 0.0
    for start in range(windows):
        score = window_score(rows, start)
        if score is None:
            continue
        recency = windows - start  # newest window weighs most
        weighted += score * recency
        weight_used += recency
    base = weighted / weight_used if weight_used else None

    # Is revenue growth speeding up or slowing down vs. the prior quarter?
    rev_now, rev_prev = yoy(rows, "growthRevenue", 0), yoy(rows, "growthRevenue", 1)
    trend, adjustment = "Unknown", 0
    if rev_now is not None and rev_prev is not None:
        delta = rev_now - rev_prev
        if delta > ACCEL_THRESHOLD:
            trend, adjustment = "Accelerating", 1
        elif delta < -ACCEL_THRESHOLD:
            trend, adjustment = "Decelerating", -1
        else:
            trend = "Steady"

    final = None if base is None else max(1.0, min(10.0, round(base + adjustment, 1)))
    return GrowthScore(score=final, band=score_label(final), trend=trend)
