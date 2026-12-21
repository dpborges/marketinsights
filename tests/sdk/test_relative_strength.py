"""Shared relative-strength math.

Run: uv run pytest tests/sdk/test_relative_strength.py --no-cov -q
"""

import pytest

from mi_sdk.services.relative_strength import (
    RelativeStrengthCalculator,
    excess_return_pct,
    return_pct,
    rs_ratio,
)


def test_return_pct() -> None:
    assert return_pct(112.0, 100.0) == pytest.approx(12.0)
    assert return_pct(90.0, 100.0) == pytest.approx(-10.0)
    assert return_pct(10.0, 0.0) is None
    assert return_pct(10.0, -5.0) is None


def test_excess_return_and_rs_ratio() -> None:
    assert excess_return_pct(12.0, 5.0) == pytest.approx(7.0)
    assert rs_ratio(12.0, 5.0) == pytest.approx(1.12 / 1.05)
    assert rs_ratio(-10.0, -10.0) == pytest.approx(1.0)
    assert rs_ratio(5.0, -100.0) is None


def test_ratio_equals_price_relative() -> None:
    stock = return_pct(150.0, 120.0)
    bench = return_pct(410.0, 400.0)
    assert stock is not None and bench is not None
    assert rs_ratio(stock, bench) == pytest.approx((150 / 120) / (410 / 400))


def test_calculator_namespace() -> None:
    assert RelativeStrengthCalculator.rs_ratio(12.0, 5.0) == rs_ratio(12.0, 5.0)
