"""Pure actual-vs-estimate logic: diffs, surprises, statuses, row classification."""

from decimal import Decimal

import pytest

from mi_sdk.services.earnings_estimates import (
    estimate_record,
    evaluate_metric,
    is_reported,
    overall_status,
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
