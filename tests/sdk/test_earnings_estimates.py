"""Pure actual-vs-estimate logic: diffs, surprises, statuses, row classification."""

from decimal import Decimal

import pytest

from mi_sdk.services.earnings_estimates import (
    beat_streak,
    estimate_record,
    evaluate_metric,
    is_reported,
    overall_status,
    surprise_pct,
    surprise_summary,
    to_decimal,
)

D = Decimal


@pytest.mark.parametrize(
    ("actual", "estimated", "expected"),
    [
        (D("1.10"), D("1.00"), (D("0.10"), D("0.1000"), "beat")),
        (D("0.90"), D("1.00"), (D("-0.10"), D("-0.1000"), "miss")),
        (D("1.00"), D("1.00"), (D("0.00"), D("0.0000"), "meet")),
        # Negative estimate: surprise divides by |estimate|, so beating it is positive.
        (D("0.05"), D("-0.20"), (D("0.25"), D("1.2500"), "beat")),
        (D("0.05"), D("0"), (D("0.05"), None, "beat")),
        (None, D("1.00"), (None, None, "pending")),
        (D("1.00"), None, (None, None, "pending")),
    ],
)
def test_evaluate_metric(
    actual: Decimal | None, estimated: Decimal | None, expected: tuple[object, ...]
) -> None:
    assert evaluate_metric(actual, estimated) == expected


def test_surprise_rounds_half_up_to_four_places() -> None:
    assert evaluate_metric(D("2"), D("3"))[1] == D("-0.3333")
    assert evaluate_metric(D("1.000015"), D("1"))[1] == D("0.0000")
    assert evaluate_metric(D("1.00005"), D("1"))[1] == D("0.0001")


@pytest.mark.parametrize(
    ("eps", "revenue", "expected"),
    [
        ("beat", "beat", "doubleBeat"),
        ("miss", "miss", "doubleMiss"),
        ("beat", "miss", "split"),
        ("meet", "meet", "split"),
        ("beat", "pending", "pending"),
        ("pending", "pending", "pending"),
    ],
)
def test_overall_status(eps: str, revenue: str, expected: str) -> None:
    assert overall_status(eps, revenue) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1.62, D("1.62")),
        (57006000000, D("57006000000")),
        ("0.5", D("0.5")),
        (None, None),
        (True, None),
        (float("nan"), None),
        ("n/a", None),
        ({}, None),
    ],
)
def test_to_decimal(value: object, expected: Decimal | None) -> None:
    assert to_decimal(value) == expected


def test_is_reported() -> None:
    assert is_reported({"epsActual": 1.3, "revenueActual": None})
    assert is_reported({"epsActual": None, "revenueActual": 100})
    assert not is_reported({"epsActual": None, "revenueActual": None})


def test_estimate_record() -> None:
    record = estimate_record(
        {
            "symbol": "NVDA",
            "date": "2026-11-19",
            "epsActual": 1.30,
            "epsEstimated": 1.25,
            "revenueActual": 57006000000,
            "revenueEstimated": 54920000000,
            "lastUpdated": "2026-11-20",
        }
    )
    assert record == {
        "date": "2026-11-19",
        "epsActual": D("1.3"),
        "epsEstimated": D("1.25"),
        "epsDiff": D("0.05"),
        "epsSurprise": D("0.0400"),
        "epsStatus": "beat",
        "revenueActual": D("57006000000"),
        "revenueEstimated": D("54920000000"),
        "revenueDiff": D("2086000000"),
        "revenueSurprise": D("0.0380"),
        "revenueStatus": "beat",
        "overallStatus": "doubleBeat",
        "lastUpdated": "2026-11-20",
    }


# ---------- surprise summary ----------
def quarter(
    eps: tuple[str | None, str | None],
    revenue: tuple[str | None, str | None],
    day: str = "2026-11-17",
) -> dict[str, object]:
    def dec(value: str | None) -> Decimal | None:
        return None if value is None else D(value)

    return {
        "date": day,
        "epsActual": dec(eps[0]),
        "epsEstimated": dec(eps[1]),
        "revenueActual": dec(revenue[0]),
        "revenueEstimated": dec(revenue[1]),
    }


@pytest.mark.parametrize(
    ("actual", "estimated", "expected"),
    [
        (D("2.68"), D("2.49"), D("19") / D("2.49")),  # +7.63...%
        (D("0.9"), D("1"), D("-10")),
        (D("0.05"), D("-0.20"), D("125")),  # negative estimate: sign follows the beat
        (D("1"), D("0"), None),
        (None, D("1"), None),
        (D("1"), None, None),
    ],
)
def test_surprise_pct(
    actual: Decimal | None, estimated: Decimal | None, expected: Decimal | None
) -> None:
    assert surprise_pct(actual, estimated) == expected


@pytest.mark.parametrize(
    ("quarters", "expected"),
    [
        ([("1.1", "1"), ("1.2", "1"), ("0.9", "1"), ("1.5", "1")], 2),  # miss ends it
        ([("1.1", "1"), ("1", "1"), ("1.5", "1")], 1),  # in-line ends it
        ([("1.1", "1"), ("1.2", None), ("1.5", "1")], 1),  # missing estimate ends it
        ([("1.1", "1"), (None, "1")], 1),
        ([("0.9", "1"), ("1.5", "1")], 0),
        ([("1.1", "1"), ("1.2", "1")], 2),
        ([], 0),
    ],
)
def test_beat_streak(quarters: list[tuple[str | None, str | None]], expected: int) -> None:
    rows = [quarter(eps, ("1", "1")) for eps in quarters]
    assert beat_streak(rows, "epsActual", "epsEstimated") == expected


def test_surprise_summary() -> None:
    quarters = [
        quarter(("2.68", "2.49"), ("115844000000", "109280400000"), "2026-11-17"),
        quarter(("2.22", "2.09"), ("96221000000", "92212870000"), "2026-08-26"),
        quarter(("1.00", "0"), ("90", "100"), "2026-05-28"),  # zero EPS estimate
        quarter(("1.10", "1.00"), ("110", None), "2026-02-25"),
    ]
    assert surprise_summary(quarters) == {
        "quartersEvaluated": 4,
        "asOfDate": "2026-11-17",
        "latestEpsSurprisePct": D("7.63"),
        "latestRevenueSurprisePct": D("6.01"),
        # Mean of unrounded 7.6305..., 6.2200..., 10 (zero estimate skipped).
        "averageEpsSurprisePct": D("7.95"),
        # Mean of 6.0067..., 4.3466..., -10 (missing estimate skipped).
        "averageRevenueSurprisePct": D("0.12"),
        "consecutiveEpsBeats": 4,  # a zero estimate still counts as a beat (1.00 > 0)
        "epsBeatStreakCapped": True,
        "consecutiveRevenueBeats": 2,  # 90 < 100 ends it
        "revenueBeatStreakCapped": False,
    }


def test_surprise_summary_capped_streaks_and_rounding() -> None:
    quarters = [quarter(("1.00005", "1"), ("101", "100"), f"2026-0{m}-01") for m in (9, 6, 3)]
    result = surprise_summary(quarters)
    assert result["latestEpsSurprisePct"] == D("0.01")  # 0.005% rounds half-up
    assert (result["consecutiveEpsBeats"], result["epsBeatStreakCapped"]) == (3, True)
    assert (result["consecutiveRevenueBeats"], result["revenueBeatStreakCapped"]) == (3, True)
    assert result["averageRevenueSurprisePct"] == D("1.00")


def test_surprise_summary_without_estimates() -> None:
    result = surprise_summary([quarter(("1", None), ("1", None))])
    assert result["latestEpsSurprisePct"] is None
    assert result["averageEpsSurprisePct"] is None
    assert (result["consecutiveEpsBeats"], result["epsBeatStreakCapped"]) == (0, False)
