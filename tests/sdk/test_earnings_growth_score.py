"""YoY growth score: chaining, bands, trend, and labels (pure, no I/O)."""

import math
from typing import Any

import pytest

from mi_sdk.services.earnings_growth_score import (
    GROWTH_BANDS,
    KEY_FIELDS,
    MARGIN_BANDS,
    band,
    score_growth,
    score_label,
    window_score,
    yoy,
)


def rows(quarterly: float, count: int = 8, **overrides: list[Any]) -> list[dict[str, Any]]:
    """`count` rows (newest first) with every key field at `quarterly`, plus overrides."""
    data = [dict.fromkeys(KEY_FIELDS, quarterly) for _ in range(count)]
    for field, values in overrides.items():
        for row, value in zip(data, values, strict=False):
            row[field] = value
    return data


def test_yoy_chains_four_quarters() -> None:
    assert yoy(rows(0.10), "growthRevenue") == pytest.approx(1.1**4 - 1)
    assert yoy(rows(0.0, growthRevenue=[0.1, 0.0, 0.0, 0.0, 0.5]), "growthRevenue", 1) == 0.5


@pytest.mark.parametrize(
    "values",
    [
        [0.1, 0.1, 0.1],  # fewer than 4 quarters
        [0.1, None, 0.1, 0.1],  # missing
        [0.1, -1.0, 0.1, 0.1],  # value hit zero
        [0.1, -1.5, 0.1, 0.1],  # went negative
        [0.1, "0.1", 0.1, 0.1],  # not a number
        [0.1, math.nan, 0.1, 0.1],
        [0.1, True, 0.1, 0.1],
    ],
)
def test_yoy_unreliable_is_none(values: list[Any]) -> None:
    assert yoy([{"growthRevenue": value} for value in values], "growthRevenue") is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.40, (10, "Hypergrowth")),
        (0.3999, (9, "Strong")),
        (0.15, (8, "Strong")),
        (0.10, (7, "Double-digit")),
        (0.07, (6, "High single-digit")),
        (0.04, (5, "Mid single-digit")),
        (0.01, (4, "Low single-digit")),
        (-0.01, (3, "Flat")),
        (-0.10, (2, "Declining")),
        (-0.11, (1, "Contracting")),
    ],
)
def test_growth_band_edges(value: float, expected: tuple[int, str]) -> None:
    assert band(value, GROWTH_BANDS) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0.05, (10, "Strong expansion")),
        (0.02, (8, "Expanding")),
        (0.005, (6, "Slightly expanding")),
        (-0.005, (5, "Stable")),
        (-0.02, (4, "Slightly contracting")),
        (-0.05, (2, "Contracting")),
        (-0.06, (1, "Sharp contraction")),
    ],
)
def test_margin_band_edges(value: float, expected: tuple[int, str]) -> None:
    assert band(value, MARGIN_BANDS) == expected


@pytest.mark.parametrize(
    ("score", "label"),
    [
        (None, None),
        (10.0, "Hypergrowth"),
        (8.5, "Strong"),
        (8.4, "Strong"),
        (6.5, "Double-digit"),
        (6.4, "High single-digit"),
        (3.0, "Flat"),
        (1.0, "Contracting"),
    ],
)
def test_score_label_rounds_half_up(score: float | None, label: str | None) -> None:
    assert score_label(score) == label


def test_steady_growth_score() -> None:
    # 2.5%/quarter -> ~10.4% YoY: growth fields band 7; margin ratio +10.4% -> 10.
    result = score_growth(rows(0.025))
    assert result.trend == "Steady"
    assert result.score == pytest.approx(round(7 * 0.9 + 10 * 0.1, 1))
    assert result.band == "Double-digit"


def test_accelerating_adds_one_and_decelerating_subtracts_one() -> None:
    accelerating = rows(0.0, growthRevenue=[0.10, 0.0, 0.0, 0.0, 0.0])
    decelerating = rows(0.0, growthRevenue=[0.0, 0.0, 0.0, 0.0, 0.10])
    assert score_growth(accelerating).trend == "Accelerating"
    assert score_growth(decelerating).trend == "Decelerating"
    # 8 rows -> 5 windows. Window 0 has revenue YoY +10% (band 7); the rest are flat.
    newest = 7 * 0.30 + 3 * 0.60 + 5 * 0.10  # 4.4
    flat = 3 * 0.30 + 3 * 0.60 + 5 * 0.10  # 3.2
    assert window_score(accelerating, 0) == pytest.approx(newest)
    assert window_score(accelerating, 1) == pytest.approx(flat)
    average = (newest * 5 + flat * (4 + 3 + 2 + 1)) / 15  # 3.6
    assert score_growth(accelerating).score == pytest.approx(round(average + 1, 1))  # 4.6
    # Decelerating: the +10% quarter (row 4) is in windows 1-4, not the newest window.
    average = (flat * 5 + newest * (4 + 3 + 2 + 1)) / 15  # 4.0
    assert score_growth(decelerating).score == pytest.approx(round(average - 1, 1))


def test_longer_history_changes_the_score() -> None:
    # Strong recent year (+5%/quarter), weak older years (-3%/quarter).
    recent, older = 0.05, -0.03
    eight = rows(recent, count=4) + rows(older, count=4)
    sixteen = rows(recent, count=4) + rows(older, count=12)
    assert score_growth(eight).score != score_growth(sixteen).score
    assert score_growth(sixteen).score < score_growth(eight).score  # more weak history


def test_newer_windows_weigh_more() -> None:
    strong, weak = 0.05, -0.03
    improving = rows(strong, count=4) + rows(weak, count=4)  # strong is newest
    worsening = rows(weak, count=4) + rows(strong, count=4)  # strong is oldest
    assert score_growth(improving).score > score_growth(worsening).score  # type: ignore[operator]


def test_identical_quarters_score_the_same_for_any_length() -> None:
    assert score_growth(rows(0.025, count=8)).score == score_growth(rows(0.025, count=16)).score


def test_score_is_clamped() -> None:
    assert score_growth(rows(0.5, growthRevenue=[0.9, 0, 0, 0, 0])).score == 10.0
    assert score_growth(rows(-0.5, growthRevenue=[-0.9, 0, 0, 0, -0.1])).score == 1.0


def test_too_few_rows_is_unknown() -> None:
    result = score_growth(rows(0.05, count=3))
    assert (result.score, result.band, result.trend) == (None, None, "Unknown")


def test_trend_unknown_with_only_four_quarters() -> None:
    result = score_growth(rows(0.025, count=4))
    assert result.score is not None
    assert result.trend == "Unknown"


def test_unreliable_fields_are_left_out_of_the_weights() -> None:
    # Only revenue is usable: score is its band alone.
    data = [{"growthRevenue": 0.025} for _ in range(8)]
    result = score_growth(data)
    assert result.score == 7.0
    assert result.band == "Double-digit"
