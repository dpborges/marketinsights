"""Wilder RSI and its classifications.

Run: uv run pytest tests/sdk/test_rsi_calculations.py --no-cov -q
"""

import pytest

from mi_sdk.services.rsi_calculations import momentum, rsi_trend, wilder_rsi, zone

# Wilder's 14-period worked example (as published by StockCharts).
TEXTBOOK = [
    44.3389,
    44.0902,
    44.1497,
    43.6124,
    44.3278,
    44.8264,
    45.0955,
    45.4245,
    45.8433,
    46.0826,
    45.8931,
    46.0328,
    45.6140,
    46.2820,
    46.2820,
    46.0028,
    46.0328,
    46.4116,
    46.2222,
    45.6439,
]


def test_wilder_rsi_matches_textbook() -> None:
    values = wilder_rsi(TEXTBOOK, 14)
    assert values[:14] == [None] * 14
    assert [round(v, 2) for v in values[14:]] == [70.53, 66.32, 66.55, 69.41, 66.36, 57.97]


def test_edge_series() -> None:
    assert wilder_rsi([1, 2, 3, 4], 2)[-1] == 100.0  # gains only
    assert wilder_rsi([5, 5, 5, 5], 2)[-1] is None  # flat: undefined
    assert wilder_rsi([3, 2, 1, 0.5], 2)[-1] == 0.0  # losses only
    assert wilder_rsi([1, 2], 2) == [None, None]  # too short


@pytest.mark.parametrize(
    ("rsi", "expected"),
    [
        (None, None),
        (70.01, "OVERBOUGHT"),
        (70.0, "STRONG_BULLISH"),
        (60.0, "MODERATE_BULLISH"),
        (60.01, "STRONG_BULLISH"),
        (50.0, "MODERATE_BEARISH"),
        (50.01, "MODERATE_BULLISH"),
        (40.0, "STRONG_BEARISH"),
        (30.0, "STRONG_BEARISH"),
        (29.99, "OVERSOLD"),
    ],
)
def test_zones(rsi: float | None, expected: str | None) -> None:
    assert zone(rsi) == expected


def test_momentum_and_trend() -> None:
    assert momentum(50.0) == "BULLISH" and momentum(49.99) == "BEARISH" and momentum(None) is None
    assert rsi_trend(62.45, 58.20) == "RISING"
    assert rsi_trend(58.0, 59.5) == "FALLING"
    assert rsi_trend(58.0, 58.9) == "FLAT"
    assert rsi_trend(58.0, None) is None
