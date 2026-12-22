"""Pure volume-analysis math: relative volume, OBV, price trend and a combined signal.

Windows (sessions, ascending): P = the last `n` sessions; B = the `baseline_days`
sessions immediately before P (no overlap). All thresholds are module constants
so the docs and the LLM view can quote them.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any

from .relative_strength import return_pct

# relativeVolume (period average / baseline average) bands, lower bounds inclusive.
VOLUME_BANDS: tuple[tuple[float, str], ...] = (
    (2.00, "VERY_HIGH"),
    (1.20, "ABOVE_AVERAGE"),
    (0.80, "AVERAGE"),
    (0.00, "BELOW_AVERAGE"),
)
PRICE_TREND_THRESHOLD_PCT = 2.0  # |price change %| above this is RISING / FALLING
OBV_TREND_THRESHOLD_PCT = 10.0  # |OBV change as % of period volume| above this is RISING / FALLING
HIGH_VOLUME = frozenset({"ABOVE_AVERAGE", "VERY_HIGH"})

SIGNALS: dict[str, str] = {
    "BEARISH_DIVERGENCE": "Price rising while OBV falls: the advance lacks buying support.",
    "BULLISH_DIVERGENCE": "Price falling while OBV rises: selling is being absorbed.",
    "BULLISH_CONFIRMATION": "Price and OBV rising on above-average volume: volume confirms the advance.",
    "BEARISH_CONFIRMATION": "Price and OBV falling on above-average volume: volume confirms the decline.",
    "WEAK_ADVANCE": "Price rising on below-average volume: the advance has little participation.",
    "LOW_VOLUME_PULLBACK": "Price falling on below-average volume: a light-volume pullback.",
    "ACCUMULATION": "Price flat on above-average volume with OBV rising: possible accumulation.",
    "DISTRIBUTION": "Price flat on above-average volume with OBV falling: possible distribution.",
    "NEUTRAL": "No clear volume signal.",
}


def classify_volume(relative_volume: float | None) -> str | None:
    if relative_volume is None:
        return None
    for floor, label in VOLUME_BANDS:
        if relative_volume >= floor:
            return label
    return "BELOW_AVERAGE"


def trend(value: float | None, threshold: float) -> str | None:
    """RISING above +threshold, FALLING below -threshold, else FLAT; None stays None."""
    if value is None:
        return None
    if value > threshold:
        return "RISING"
    if value < -threshold:
        return "FALLING"
    return "FLAT"


def obv_series(closes: Sequence[float], volumes: Sequence[int]) -> list[int]:
    """On-Balance Volume, starting at 0 on the first session."""
    values = [0]
    for index in range(1, len(closes)):
        step = 0
        if closes[index] > closes[index - 1]:
            step = volumes[index]
        elif closes[index] < closes[index - 1]:
            step = -volumes[index]
        values.append(values[-1] + step)
    return values


def volume_signal(price: str | None, obv: str | None, volume: str | None) -> str:
    """Combine the three trends; the first matching rule wins."""
    if price == "RISING" and obv == "FALLING":
        return "BEARISH_DIVERGENCE"
    if price == "FALLING" and obv == "RISING":
        return "BULLISH_DIVERGENCE"
    if price == "RISING" and obv == "RISING" and volume in HIGH_VOLUME:
        return "BULLISH_CONFIRMATION"
    if price == "FALLING" and obv == "FALLING" and volume in HIGH_VOLUME:
        return "BEARISH_CONFIRMATION"
    if price == "RISING" and volume == "BELOW_AVERAGE":
        return "WEAK_ADVANCE"
    if price == "FALLING" and volume == "BELOW_AVERAGE":
        return "LOW_VOLUME_PULLBACK"
    if price == "FLAT" and volume in HIGH_VOLUME:
        if obv == "RISING":
            return "ACCUMULATION"
        if obv == "FALLING":
            return "DISTRIBUTION"
    return "NEUTRAL"


def _empty(status: str, n: int, baseline_days: int) -> dict[str, Any]:
    return {
        "status": status,
        "tradingDays": n,
        "startDate": None,
        "endDate": None,
        "baselineStartDate": None,
        "baselineEndDate": None,
        "price": {"startPrice": None, "endPrice": None, "changePct": None, "trend": None},
        "volume": {
            "averageDailyVolume": None,
            "baselineAverageVolume": None,
            "baselineDays": baseline_days,
            "relativeVolume": None,
            "volumeChangePct": None,
            "aboveAverageDays": None,
            "aboveAverageDaysPct": None,
            "classification": None,
        },
        "obv": {
            "startValue": None,
            "endValue": None,
            "changePctOfVolume": None,
            "trend": None,
        },
        "volumeSignal": None,
    }


def analyze_window(
    dates: Sequence[date],
    closes: Sequence[Decimal],
    volumes: Sequence[int | None],
    n: int,
    baseline_days: int,
) -> dict[str, Any]:
    """Analyze the last `n` sessions against the `baseline_days` sessions before them.

    Inputs are ascending and equally long. Returns the canonical period record
    (without symbol/period). `status` is "ok", "insufficient_history" or
    "not_meaningful"; metrics are null unless it is "ok".
    """
    needed = n + baseline_days
    if len(dates) < needed:
        return _empty("insufficient_history", n, baseline_days)
    window = slice(len(dates) - needed, len(dates))
    w_dates, w_closes, w_volumes = list(dates[window]), list(closes[window]), list(volumes[window])
    record = _empty("not_meaningful", n, baseline_days)
    record.update(
        startDate=w_dates[baseline_days].isoformat(),
        endDate=w_dates[-1].isoformat(),
        baselineStartDate=w_dates[0].isoformat(),
        baselineEndDate=w_dates[baseline_days - 1].isoformat(),
    )
    if any(volume is None or volume < 0 for volume in w_volumes):
        return record
    vols = [int(volume) for volume in w_volumes if volume is not None]
    base_vols, period_vols = vols[:baseline_days], vols[baseline_days:]
    base_avg = sum(base_vols) / baseline_days
    period_avg = sum(period_vols) / n
    if base_avg <= 0:
        return record

    relative = period_avg / base_avg
    above = sum(1 for volume in period_vols if volume > base_avg)
    classification = classify_volume(relative)

    start_close, end_close = w_closes[baseline_days - 1], w_closes[-1]
    change = return_pct(float(end_close), float(start_close))
    price_trend = trend(change, PRICE_TREND_THRESHOLD_PCT)

    obv = obv_series([float(close) for close in w_closes], vols)
    obv_start, obv_end = obv[baseline_days - 1], obv[-1]
    period_total = sum(period_vols)
    obv_pct = (obv_end - obv_start) / period_total * 100 if period_total else None
    obv_trend = trend(obv_pct, OBV_TREND_THRESHOLD_PCT)

    record.update(
        status="ok",
        price={
            "startPrice": start_close,
            "endPrice": end_close,
            "changePct": None if change is None else round(change, 2),
            "trend": price_trend,
        },
        volume={
            "averageDailyVolume": round(period_avg),
            "baselineAverageVolume": round(base_avg),
            "baselineDays": baseline_days,
            "relativeVolume": round(relative, 2),
            "volumeChangePct": round((relative - 1) * 100, 2),
            "aboveAverageDays": above,
            "aboveAverageDaysPct": round(above / n * 100, 1),
            "classification": classification,
        },
        obv={
            "startValue": obv_start,
            "endValue": obv_end,
            "changePctOfVolume": None if obv_pct is None else round(obv_pct, 2),
            "trend": obv_trend,
        },
        volumeSignal=volume_signal(price_trend, obv_trend, classification),
    )
    return record
