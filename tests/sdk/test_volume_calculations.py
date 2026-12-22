"""Pure volume-analysis math.

Run: uv run pytest tests/sdk/test_volume_calculations.py --no-cov -q
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from mi_sdk.services.volume_calculations import (
    SIGNALS,
    analyze_window,
    classify_volume,
    obv_series,
    trend,
    volume_signal,
)


@pytest.mark.parametrize(
    "relative,label",
    [
        (None, None),
        (0.0, "BELOW_AVERAGE"),
        (0.79, "BELOW_AVERAGE"),
        (0.80, "AVERAGE"),
        (1.19, "AVERAGE"),
        (1.20, "ABOVE_AVERAGE"),
        (1.99, "ABOVE_AVERAGE"),
        (2.00, "VERY_HIGH"),
    ],
)
def test_classify_volume_bands(relative: float | None, label: str | None) -> None:
    assert classify_volume(relative) == label


def test_trend_thresholds() -> None:
    assert trend(2.01, 2.0) == "RISING"
    assert trend(2.0, 2.0) == "FLAT"
    assert trend(-2.0, 2.0) == "FLAT"
    assert trend(-2.01, 2.0) == "FALLING"
    assert trend(None, 2.0) is None


def test_obv_adds_on_up_days_subtracts_on_down_days() -> None:
    assert obv_series([10, 11, 11, 9, 12], [5, 100, 200, 300, 400]) == [0, 100, 100, -200, 200]


@pytest.mark.parametrize(
    "price,obv,volume,signal",
    [
        ("RISING", "FALLING", "VERY_HIGH", "BEARISH_DIVERGENCE"),
        ("FALLING", "RISING", "AVERAGE", "BULLISH_DIVERGENCE"),
        ("RISING", "RISING", "ABOVE_AVERAGE", "BULLISH_CONFIRMATION"),
        ("FALLING", "FALLING", "VERY_HIGH", "BEARISH_CONFIRMATION"),
        ("RISING", "RISING", "BELOW_AVERAGE", "WEAK_ADVANCE"),
        ("FALLING", "FLAT", "BELOW_AVERAGE", "LOW_VOLUME_PULLBACK"),
        ("FLAT", "RISING", "ABOVE_AVERAGE", "ACCUMULATION"),
        ("FLAT", "FALLING", "VERY_HIGH", "DISTRIBUTION"),
        ("RISING", "RISING", "AVERAGE", "NEUTRAL"),
        ("FLAT", "FLAT", "ABOVE_AVERAGE", "NEUTRAL"),
        (None, None, None, "NEUTRAL"),
    ],
)
def test_signal_rules(price: str, obv: str, volume: str, signal: str) -> None:
    assert volume_signal(price, obv, volume) == signal
    assert signal in SIGNALS


def series(count: int) -> list[date]:
    start = date(2026, 1, 1)
    return [start + timedelta(days=i) for i in range(count)]


def test_analyze_window_metrics_and_windows() -> None:
    # 5 baseline sessions at 100 volume, then a 2-session period at 150 and 120.
    dates = series(8)  # one extra leading session must be ignored
    closes = [Decimal(v) for v in ("9", "10", "10", "10", "10", "10", "10.5", "11")]
    volumes: list[int | None] = [999, 100, 100, 100, 100, 100, 150, 120]
    record = analyze_window(dates, closes, volumes, n=2, baseline_days=5)

    assert record["status"] == "ok"
    assert (record["baselineStartDate"], record["baselineEndDate"]) == ("2026-01-02", "2026-01-06")
    assert (record["startDate"], record["endDate"]) == ("2026-01-07", "2026-01-08")
    assert record["price"] == {
        "startPrice": Decimal("10"),
        "endPrice": Decimal("11"),
        "changePct": 10.0,
        "trend": "RISING",
    }
    assert record["volume"] == {
        "averageDailyVolume": 135,
        "baselineAverageVolume": 100,
        "baselineDays": 5,
        "relativeVolume": 1.35,
        "volumeChangePct": 35.0,
        "aboveAverageDays": 2,
        "aboveAverageDaysPct": 100.0,
        "classification": "ABOVE_AVERAGE",
    }
    # OBV: flat baseline closes -> 0 at the baseline end; +150 and +120 in the period.
    assert record["obv"] == {
        "startValue": 0,
        "endValue": 270,
        "changePctOfVolume": 100.0,
        "trend": "RISING",
    }
    assert record["volumeSignal"] == "BULLISH_CONFIRMATION"


def test_insufficient_history_and_not_meaningful() -> None:
    short = analyze_window(series(6), [Decimal(1)] * 6, [1] * 6, n=2, baseline_days=5)
    assert short["status"] == "insufficient_history"
    assert short["volume"]["relativeVolume"] is None and short["startDate"] is None

    zero_base = analyze_window(series(7), [Decimal(1)] * 7, [0] * 5 + [10, 10], 2, 5)
    assert zero_base["status"] == "not_meaningful"
    assert zero_base["startDate"] == "2026-01-06" and zero_base["volumeSignal"] is None

    missing = analyze_window(series(7), [Decimal(1)] * 7, [1, 1, None, 1, 1, 1, 1], 2, 5)
    assert missing["status"] == "not_meaningful"
