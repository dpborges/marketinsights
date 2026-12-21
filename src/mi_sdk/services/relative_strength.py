"""Pure relative-performance math shared by sector and technical services.

All returns are in percent units (12.0 means +12%). Functions return None
instead of a made-up number when a value is not meaningful (non-positive base).
"""

from __future__ import annotations


def return_pct(end: float, start: float) -> float | None:
    """Percent change from `start` to `end`; None when `start` is not positive."""
    if start <= 0:
        return None
    return (end - start) / start * 100.0


def excess_return_pct(stock_pct: float, benchmark_pct: float) -> float:
    """Stock return minus benchmark return, in percentage points."""
    return stock_pct - benchmark_pct


def rs_ratio(stock_pct: float, benchmark_pct: float) -> float | None:
    """(1 + stock return) / (1 + benchmark return); above 1 means outperforming.

    Equals (stock end/start) / (benchmark end/start). None when the benchmark
    lost 100% or more (denominator not positive).
    """
    denominator = 1 + benchmark_pct / 100.0
    if denominator <= 0:
        return None
    return (1 + stock_pct / 100.0) / denominator


class RelativeStrengthCalculator:
    """Namespace for the relative-strength functions (no state)."""

    return_pct = staticmethod(return_pct)
    excess_return_pct = staticmethod(excess_return_pct)
    rs_ratio = staticmethod(rs_ratio)
