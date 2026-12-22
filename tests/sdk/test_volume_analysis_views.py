"""Standard and LLM views of one canonical volume-analysis result.

Run: uv run pytest tests/sdk/test_volume_analysis_views.py --no-cov -q
"""

from decimal import Decimal
from typing import Any

import pytest

from mi_sdk.domain.response_view import ResponseView
from mi_sdk.services.volume_calculations import SIGNALS
from mi_sdk.views.volume_analysis import interpretation, render, to_llm, to_standard


def ok_period(signal: str = "BULLISH_CONFIRMATION", change: float = 6.2) -> dict[str, Any]:
    return {
        "period": "2W",
        "status": "ok",
        "tradingDays": 10,
        "startDate": "2026-12-07",
        "endDate": "2026-12-18",
        "baselineStartDate": "2026-09-24",
        "baselineEndDate": "2026-12-04",
        "price": {
            "startPrice": Decimal("170.00"),
            "endPrice": Decimal("180.54"),
            "changePct": change,
            "trend": "RISING" if change > 2 else ("FALLING" if change < -2 else "FLAT"),
        },
        "volume": {
            "averageDailyVolume": 135000000,
            "baselineAverageVolume": 100000000,
            "baselineDays": 50,
            "relativeVolume": 1.35,
            "volumeChangePct": 35.0,
            "aboveAverageDays": 8,
            "aboveAverageDaysPct": 80.0,
            "classification": "ABOVE_AVERAGE",
        },
        "obv": {
            "startValue": 120000000,
            "endValue": 180000000,
            "changePctOfVolume": 44.44,
            "trend": "RISING",
        },
        "volumeSignal": signal,
    }


def canonical(*periods: dict[str, Any]) -> dict[str, Any]:
    return {
        "asOfDate": "2026-12-21",
        "baselineDays": 50,
        "volumeAnalysis": [{"symbol": "NVDA", "periods": list(periods)}],
        "errors": [
            {"symbol": "BAD", "code": "SYMBOL_NOT_FOUND", "message": "No data", "retryable": False}
        ],
        "summary": {"requested": 2, "successful": 1, "failed": 1},
    }


def test_standard_view_keeps_every_number() -> None:
    view = to_standard(canonical(ok_period()))
    assert view["view"] == "standard" and view["summary"]["failed"] == 1
    (record,) = view["analyses"]
    assert record["symbol"] == "NVDA" and record["period"] == "2W"
    assert record["volume"]["averageDailyVolume"] == 135000000
    assert record["volume"]["baselineStartDate"] == "2026-09-24"
    assert record["obv"] == {
        "startValue": 120000000,
        "endValue": 180000000,
        "changePctOfVolume": 44.44,
        "trend": "RISING",
    }
    assert record["priceTrend"] == "RISING"
    assert record["volumeSignal"] == "BULLISH_CONFIRMATION"
    assert record["price"]["endPrice"] == Decimal("180.54")


def test_llm_view_is_analysis_first_with_evidence() -> None:
    view = to_llm(canonical(ok_period()))
    assert view["view"] == "llm"
    assert set(view["definitions"]) >= {"relativeVolume", "volumeClassification", "signals"}
    assert view["errors"] == [{"symbol": "BAD", "message": "No data"}]
    (record,) = view["analyses"]
    assert list(record)[:5] == ["symbol", "period", "sessions", "signal", "interpretation"]
    assert record["aboveAverageDays"] == "8 of 10"
    assert record["obvChangePctOfVolume"] == 44.44
    text = str(record)
    assert "135000000" not in text and "180000000" not in text  # raw counts dropped
    assert "definitions" not in record  # sent once per response, not per record


def test_interpretation_sentence() -> None:
    assert interpretation(ok_period(), 50) == (
        "Price rose 6.2% over 10 sessions on 1.35× its 50-session baseline volume "
        "(8 of 10 days above average), with OBV rising. Volume confirms the advance."
    )
    flat = ok_period("ACCUMULATION", change=0.4)
    assert interpretation(flat, 50).startswith("Price was roughly flat (+0.4%)")


@pytest.mark.parametrize("signal", list(SIGNALS))
def test_every_signal_has_an_interpretation(signal: str) -> None:
    text = interpretation(ok_period(signal), 50)
    assert text.endswith(".") and "over 10 sessions" in text


def test_non_ok_periods() -> None:
    period = ok_period()
    period.update(status="insufficient_history", volumeSignal=None)
    llm = to_llm(canonical(period))["analyses"][0]
    assert llm == {
        "symbol": "NVDA",
        "period": "2W",
        "sessions": 10,
        "status": "insufficient_history",
        "note": "Not enough trading history for this period plus its baseline.",
    }
    assert to_standard(canonical(period))["analyses"][0]["status"] == "insufficient_history"


def test_render_dispatch() -> None:
    result = canonical(ok_period())
    assert render(result, ResponseView.LLM)["view"] == "llm"
    assert render(result, ResponseView.STANDARD)["view"] == "standard"
