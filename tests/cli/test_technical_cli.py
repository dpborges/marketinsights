"""`mi technical relative-strength` with the service mocked.

Run: uv run pytest tests/cli/test_technical_cli.py --no-cov -q
"""

import json
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from typer.testing import CliRunner

from mi_sdk.cli import technical_cli
from mi_sdk.cli.main import app
from mi_sdk.services.exceptions import MarketDataError

RESULT: dict[str, Any] = {
    "asOfDate": "2026-12-21",
    "benchmark": {
        "symbol": "SPY",
        "periods": [
            {
                "period": "1M",
                "startDate": "2026-11-18",
                "endDate": "2026-12-18",
                "startPrice": Decimal("600"),
                "endPrice": Decimal("630"),
                "returnPct": 5.0,
            }
        ],
    },
    "relativeStrength": [
        {
            "symbol": "NVDA",
            "periods": [
                {
                    "period": "1M",
                    "status": "ok",
                    "startDate": "2026-11-18",
                    "endDate": "2026-12-18",
                    "startPrice": Decimal("150"),
                    "endPrice": Decimal("168"),
                    "returnPct": 12.0,
                    "excessReturnPct": 7.0,
                    "rsRatio": 1.0667,
                    "outperformedBenchmark": True,
                }
            ],
        }
    ],
    "errors": [
        {"symbol": "BAD", "code": "SYMBOL_NOT_FOUND", "message": "nope", "retryable": False}
    ],
    "summary": {"requested": 2, "successful": 1, "failed": 1},
}


VOLUME_RESULT: dict[str, Any] = {
    "asOfDate": "2026-12-21",
    "baselineDays": 50,
    "volumeAnalysis": [
        {
            "symbol": "NVDA",
            "periods": [
                {
                    "period": "2W",
                    "status": "ok",
                    "tradingDays": 10,
                    "startDate": "2026-12-07",
                    "endDate": "2026-12-18",
                    "baselineStartDate": "2026-09-24",
                    "baselineEndDate": "2026-12-04",
                    "price": {
                        "startPrice": Decimal("170"),
                        "endPrice": Decimal("180.54"),
                        "changePct": 6.2,
                        "trend": "RISING",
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
                        "startValue": 1,
                        "endValue": 2,
                        "changePctOfVolume": 44.44,
                        "trend": "RISING",
                    },
                    "volumeSignal": "BULLISH_CONFIRMATION",
                }
            ],
        }
    ],
    "errors": [],
    "summary": {"requested": 1, "successful": 1, "failed": 0},
}


RSI_RESULT: dict[str, Any] = {
    "asOfDate": "2026-12-18",
    "periodLength": 14,
    "timeframe": "1day",
    "rsi": [
        {
            "symbol": "NVDA",
            "status": "ok",
            "date": "2026-12-18",
            "close": Decimal("178.45"),
            "rsi": 72.5,
            "previousRsi": 68.1,
            "rsiChange": 4.4,
            "rsiTrend": "RISING",
            "zone": "OVERBOUGHT",
            "momentum": "BULLISH",
            "overbought": True,
            "oversold": False,
            "history": [{"date": "2026-12-18", "close": Decimal("178.45"), "rsi": 72.5}],
        },
        {
            "symbol": "NEW",
            "status": "insufficient_history",
            "date": "2026-12-18",
            "close": None,
            "rsi": None,
            "previousRsi": None,
            "rsiChange": None,
            "rsiTrend": None,
            "zone": None,
            "momentum": None,
            "overbought": None,
            "oversold": None,
            "history": [],
        },
    ],
    "errors": [],
    "summary": {"requested": 2, "successful": 2, "failed": 0},
}


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    svc = AsyncMock()
    svc.get_relative_strength.return_value = RESULT
    svc.get_volume_analysis.return_value = VOLUME_RESULT
    svc.get_rsi.return_value = RSI_RESULT
    factory = Mock()
    factory.return_value.create_technical_service.return_value = svc
    monkeypatch.setattr(technical_cli, "ServiceFactory", factory)
    monkeypatch.setattr(technical_cli, "SDKSettings", Mock())
    return svc


def test_table_output(service: AsyncMock) -> None:
    result = CliRunner().invoke(
        app,
        ["technical", "relative-strength", "-s", "nvda,bad", "-b", "qqq", "-p", "1M"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 0, result.output
    service.get_relative_strength.assert_awaited_once_with(["nvda", "bad"], "qqq", "1M")
    for text in ("Relative strength vs SPY", "+12.00%", "+7.00 pp", "1.0667", "SYMBOL_NOT_FOUND"):
        assert text in result.output


def test_json_output(service: AsyncMock) -> None:
    result = CliRunner().invoke(app, ["technical", "relative-strength", "-s", "NVDA", "--json"])
    assert result.exit_code == 0
    assert json.loads(result.output)["relativeStrength"][0]["periods"][0]["startPrice"] == "150"


def test_error_exit_code(service: AsyncMock) -> None:
    service.get_relative_strength.side_effect = MarketDataError("bad period", "BAD_REQUEST")
    result = CliRunner().invoke(app, ["technical", "relative-strength", "-s", "NVDA"])
    assert result.exit_code == 1
    assert "BAD_REQUEST" in result.output


def test_root_lists_both_domains() -> None:
    result = CliRunner().invoke(app, ["--help"])
    assert "sector" in result.output and "technical" in result.output


def test_volume_table(service: AsyncMock) -> None:
    result = CliRunner().invoke(
        app,
        ["technical", "volume-analysis", "-s", "nvda", "-p", "2W", "--baseline-days", "30"],
        env={"COLUMNS": "200"},
    )
    assert result.exit_code == 0, result.output
    service.get_volume_analysis.assert_awaited_once_with(["nvda"], periods="2W", baseline_days=30)
    for text in ("Volume analysis", "+6.20%", "1.35×", "8/10", "+44.44%", "BULLISH_CONFIRMATION"):
        assert text in result.output


def test_volume_llm_view(service: AsyncMock) -> None:
    result = CliRunner().invoke(
        app, ["technical", "volume-analysis", "-s", "NVDA", "--view", "llm"]
    )
    assert result.exit_code == 0
    body = json.loads(result.output)
    assert body["view"] == "llm" and body["analyses"][0]["aboveAverageDays"] == "8 of 10"


def test_volume_standard_json(service: AsyncMock) -> None:
    result = CliRunner().invoke(app, ["technical", "volume-analysis", "-s", "NVDA", "--json"])
    assert result.exit_code == 0
    assert json.loads(result.output)["analyses"][0]["price"]["endPrice"] == "180.54"


def test_rsi_table(service: AsyncMock) -> None:
    result = CliRunner().invoke(
        app, ["technical", "rsi", "-s", "nvda,new", "-n", "9"], env={"COLUMNS": "200"}
    )
    assert result.exit_code == 0, result.output
    service.get_rsi.assert_awaited_once_with(["nvda", "new"], period_length=9)
    for text in ("RSI(14)", "$178.45", "72.50", "68.10", "OVERBOUGHT", "insufficient_history"):
        assert text in result.output


def test_rsi_llm_view(service: AsyncMock) -> None:
    result = CliRunner().invoke(app, ["technical", "rsi", "-s", "NVDA", "--view", "llm"])
    assert result.exit_code == 0
    body = json.loads(result.output)
    assert body["stocks"][0]["interpretation"].startswith(
        "RSI(14) 72.50, up from 68.10: overbought"
    )
