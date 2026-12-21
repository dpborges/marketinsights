"""TechnicalService.get_relative_strength with a mocked adapter.

Run: uv run pytest tests/sdk/test_technical_service.py --no-cov -q
"""

from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import pytest

from mi_sdk.cache import MARKET_TZ
from mi_sdk.providers.common.exceptions import ProviderError
from mi_sdk.services.exceptions import MarketDataError
from mi_sdk.services.technical_service import DEFAULT_PERIODS, TechnicalService, window_days

LAST_SESSION = date(2026, 12, 18)  # Friday
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=MARKET_TZ)  # Monday morning


def sessions(count: int, end: date = LAST_SESSION) -> list[date]:
    """`count` weekdays ending at `end`, ascending."""
    days: list[date] = []
    day = end
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    return days[::-1]


def rows(closes: list[float], end: date = LAST_SESSION) -> list[dict[str, Any]]:
    """Provider-shaped rows, newest first like FMP."""
    return [
        {"date": day.isoformat(), "adjClose": close}
        for day, close in zip(sessions(len(closes), end), closes, strict=True)
    ][::-1]


def adapter_for(data: dict[str, Any]) -> AsyncMock:
    adapter = AsyncMock()

    async def get_adjusted_prices(symbol: str, from_date: str, to_date: str) -> Any:
        value = data[symbol]
        if isinstance(value, Exception):
            raise value
        return value

    adapter.get_adjusted_prices.side_effect = get_adjusted_prices
    return adapter


def service(data: dict[str, Any]) -> tuple[TechnicalService, AsyncMock]:
    adapter = adapter_for(data)
    return TechnicalService(adapter, clock=lambda: NOW), adapter


def flat(count: int, value: float, last: float | None = None) -> list[float]:
    closes = [value] * count
    if last is not None:
        closes[-1] = last
    return closes


async def test_excess_return_and_rs_ratio() -> None:
    svc, adapter = service(
        {"SPY": rows(flat(30, 100.0, 105.0)), "NVDA": rows(flat(30, 200.0, 224.0))}
    )
    result = await svc.get_relative_strength(["nvda"], periods="1d,2W")

    assert result["asOfDate"] == "2026-12-21"
    assert result["benchmark"]["symbol"] == "SPY"
    bench = result["benchmark"]["periods"]
    assert [p["period"] for p in bench] == ["1D", "2W"]
    assert bench[0]["returnPct"] == 5.0
    assert bench[0]["endDate"] == "2026-12-18" and bench[0]["startDate"] == "2026-12-17"
    assert "_returnPct" not in bench[0]

    (item,) = result["relativeStrength"]
    assert item["symbol"] == "NVDA"
    one_day = item["periods"][0]
    assert one_day == {
        "period": "1D",
        "status": "ok",
        "startDate": "2026-12-17",
        "endDate": "2026-12-18",
        "startPrice": Decimal("200.0"),
        "endPrice": Decimal("224.0"),
        "returnPct": 12.0,
        "excessReturnPct": 7.0,
        "rsRatio": 1.0667,
        "outperformedBenchmark": True,
    }
    assert result["errors"] == []
    assert result["summary"] == {"requested": 1, "successful": 1, "failed": 0}
    from_date = (date(2026, 12, 21) - timedelta(days=window_days(["1D", "2W"]))).isoformat()
    adapter.get_adjusted_prices.assert_any_await("NVDA", from_date, "2026-12-21")


async def test_default_periods_and_custom_benchmark() -> None:
    svc, adapter = service({"QQQ": rows(flat(300, 50.0)), "MSFT": rows(flat(300, 400.0))})
    result = await svc.get_relative_strength("MSFT", benchmark=" qqq ")
    assert result["benchmark"]["symbol"] == "QQQ"
    assert [p["period"] for p in result["relativeStrength"][0]["periods"]] == list(DEFAULT_PERIODS)
    assert all(p["excessReturnPct"] == 0.0 for p in result["relativeStrength"][0]["periods"])
    assert {call.args[0] for call in adapter.get_adjusted_prices.await_args_list} == {
        "QQQ",
        "MSFT",
    }


async def test_recent_listing_has_insufficient_history_per_period() -> None:
    svc, _ = service({"SPY": rows(flat(30, 100.0)), "NEW": rows(flat(5, 10.0, 11.0))})
    result = await svc.get_relative_strength(["NEW"], periods=["1D", "2W"])
    one_day, two_weeks = result["relativeStrength"][0]["periods"]
    assert one_day["status"] == "ok" and one_day["returnPct"] == 10.0
    assert two_weeks["status"] == "insufficient_history"
    assert two_weeks["returnPct"] is None and two_weeks["rsRatio"] is None


async def test_stock_uses_last_close_on_or_before_benchmark_dates() -> None:
    spy = rows(flat(30, 100.0))
    # Stock missing its row on the benchmark's start date (2026-12-17).
    stock = [row for row in rows(flat(30, 20.0, 25.0)) if row["date"] != "2026-12-17"]
    svc, _ = service({"SPY": spy, "HALT": stock})
    result = await svc.get_relative_strength(["HALT"], periods="1D")
    period = result["relativeStrength"][0]["periods"][0]
    assert period["startDate"] == "2026-12-16"
    assert period["returnPct"] == 25.0


async def test_benchmark_failure_fails_request() -> None:
    svc, _ = service(
        {
            "SPY": ProviderError("down", "FMP", "PROVIDER_UNAVAILABLE", 503, True),
            "NVDA": rows(flat(30, 1.0)),
        }
    )
    with pytest.raises(MarketDataError) as caught:
        await svc.get_relative_strength(["NVDA"], periods="1D")
    assert caught.value.error_code == "PROVIDER_UNAVAILABLE"


async def test_benchmark_without_enough_history_is_bad_request() -> None:
    svc, _ = service({"SPY": rows(flat(5, 100.0)), "NVDA": rows(flat(30, 1.0))})
    with pytest.raises(MarketDataError) as caught:
        await svc.get_relative_strength(["NVDA"], periods="2W")
    assert caught.value.error_code == "BAD_REQUEST"


async def test_failing_symbol_is_an_item_error() -> None:
    svc, _ = service(
        {
            "SPY": rows(flat(30, 100.0)),
            "NVDA": rows(flat(30, 1.0)),
            "BAD": [],
            "LIMIT": ProviderError("slow", "FMP", "RATE_LIMIT_EXCEEDED", 429, True),
        }
    )
    result = await svc.get_relative_strength(["NVDA", "BAD", "LIMIT"], periods="1D")
    assert [item["symbol"] for item in result["relativeStrength"]] == ["NVDA"]
    assert [(e["symbol"], e["code"]) for e in result["errors"]] == [
        ("BAD", "SYMBOL_NOT_FOUND"),
        ("LIMIT", "RATE_LIMIT_EXCEEDED"),
    ]
    assert result["summary"] == {"requested": 3, "successful": 1, "failed": 2}


async def test_benchmark_listed_as_symbol_is_fetched_once() -> None:
    svc, adapter = service({"SPY": rows(flat(30, 100.0, 101.0))})
    result = await svc.get_relative_strength(["SPY"], periods="1D")
    assert adapter.get_adjusted_prices.await_count == 1
    assert result["relativeStrength"][0]["periods"][0]["rsRatio"] == 1.0


@pytest.mark.parametrize(
    "call",
    [
        lambda s: s.get_relative_strength(["NVDA"], periods="7W"),
        lambda s: s.get_relative_strength(["NVDA"], periods="YTD"),
        lambda s: s.get_relative_strength(["NVDA"], periods=[]),
        lambda s: s.get_relative_strength(["NVDA"], benchmark="SPY,QQQ"),
        lambda s: s.get_relative_strength([], periods="1D"),
    ],
)
async def test_bad_input(call: Callable[[TechnicalService], Any]) -> None:
    svc, adapter = service({})
    with pytest.raises(MarketDataError) as caught:
        await call(svc)
    assert caught.value.error_code == "BAD_REQUEST"
    adapter.get_adjusted_prices.assert_not_awaited()
