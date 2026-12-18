"""Tests for the sector summary service.

Run from the project root with:
    python -m pytest tests/sdk/test_sector_summary_service.py -q
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from mi_sdk.cache import (
    MARKET_TZ,
    CacheSwitch,
    RedisCache,
    ResponseCache,
    WeekdayCalendar,
    make_key,
)
from mi_sdk.domain.exceptions import DataValidationError
from mi_sdk.services.sector_summary_service import SectorSummaryService


class StubAdapter:
    """Simple adapter stub for service tests."""

    def __init__(self, prices: dict[str, dict[str, Any]]) -> None:
        self._prices = prices
        self.calls: list[tuple[list[str], str, int]] = []

    async def get_historical_prices(
        self,
        symbols: list[str],
        as_of_date: str,
        lookback_periods: int,
    ) -> dict[str, Any]:
        self.calls.append((symbols, as_of_date, lookback_periods))
        return {
            "provider": "FMP",
            "status": "SUCCESS",
            "requestedSymbolCount": len(symbols),
            "successfulSymbolCount": len(symbols),
            "failedSymbolCount": 0,
            "prices": [
                {
                    "symbol": symbol,
                    "current": {
                        "date": as_of_date,
                        "adjustedClose": payload["current"],
                    },
                    "lookback": {
                        "date": "2026-07-02",
                        "adjustedClose": payload["lookback"],
                    },
                }
                for symbol, payload in self._prices.items()
                if symbol in symbols
            ],
        }


async def test_build_summary_uses_default_symbols_and_period() -> None:
    adapter = StubAdapter(
        {
            "SPY": {"current": 100.0, "lookback": 97.0},
            "XLB": {"current": 90.0, "lookback": 85.0},
            "XLC": {"current": 91.0, "lookback": 86.0},
            "XLE": {"current": 92.0, "lookback": 87.0},
            "XLF": {"current": 93.0, "lookback": 88.0},
            "XLI": {"current": 94.0, "lookback": 89.0},
            "XLK": {"current": 95.0, "lookback": 90.0},
            "XLP": {"current": 96.0, "lookback": 91.0},
            "XLRE": {"current": 97.0, "lookback": 92.0},
            "XLU": {"current": 98.0, "lookback": 93.0},
            "XLV": {"current": 99.0, "lookback": 94.0},
            "XLY": {"current": 100.0, "lookback": 95.0},
        }
    )
    service = SectorSummaryService(adapter=adapter)

    result = await service.build_sector_summary()

    assert result["requestedSectorCount"] == 11
    assert result["successfulSectorCount"] == 11
    assert result["benchmark"]["symbol"] == "SPY"
    assert result["period"]["periodCode"] == "2W"
    assert result["sectors"][0]["ranking"]["relativeStrengthRank"] == 1
    assert result["sectors"][0]["symbol"] == "XLB"


async def test_build_summary_supports_multiple_periods() -> None:
    adapter = StubAdapter(
        {
            "SPY": {"current": 100.0, "lookback": 97.0},
            "XLK": {"current": 95.0, "lookback": 90.0},
        }
    )
    service = SectorSummaryService(adapter=adapter)

    result = await service.build_sector_summary(
        symbols=["XLK"],
        period_codes=["2W", "1M"],
        sort_by="performance",
        sort_direction="asc",
    )

    assert result["benchmark"]["periods"][0]["periodCode"] == "2W"
    assert result["benchmark"]["periods"][1]["periodCode"] == "1M"
    assert result["sectors"][0]["symbol"] == "XLK"
    assert len(result["sectors"][0]["periods"]) == 2


async def test_build_summary_normalizes_alias_period_codes() -> None:
    adapter = StubAdapter(
        {
            "SPY": {"current": 100.0, "lookback": 97.0},
            "XLK": {"current": 95.0, "lookback": 90.0},
        }
    )
    service = SectorSummaryService(adapter=adapter)

    result = await service.build_sector_summary(
        symbols=["XLK"], period_codes=["6m", "year to date", "1 year"]
    )

    assert [period["periodCode"] for period in result["benchmark"]["periods"]] == [
        "6M",
        "YTD",
        "1Y",
    ]


async def test_build_summary_sorts_by_performance_ascending() -> None:
    adapter = StubAdapter(
        {
            "SPY": {"current": 100.0, "lookback": 100.0},
            "XLK": {"current": 110.0, "lookback": 100.0},
            "XLE": {"current": 95.0, "lookback": 100.0},
            "XLV": {"current": 105.0, "lookback": 100.0},
        }
    )
    service = SectorSummaryService(adapter=adapter)

    result = await service.build_sector_summary(
        symbols=["XLK", "XLE", "XLV"],
        period_codes=["2W"],
        sort_by="performance",
        sort_direction="asc",
    )

    assert [sector["symbol"] for sector in result["sectors"]] == ["XLE", "XLV", "XLK"]


@pytest.mark.parametrize(
    ("parameter", "value"),
    [("sort_by", "return"), ("sort_direction", "up")],
)
async def test_build_summary_rejects_invalid_sort_options(parameter: str, value: str) -> None:
    service = SectorSummaryService(adapter=StubAdapter({}))

    with pytest.raises(DataValidationError, match=parameter):
        await service.build_sector_summary(**{parameter: value})


# ---------- caching (per ETF symbol + period + as-of date) ----------
PRICES = {
    "SPY": {"current": 100.0, "lookback": 97.0},
    "XLK": {"current": 95.0, "lookback": 90.0},
    "XLF": {"current": 93.0, "lookback": 88.0},
}
WRITTEN = datetime(2026, 12, 16, 10, 0, tzinfo=MARKET_TZ)  # Wednesday 10:00 New York


class FakeStore:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.expiry: dict[str, int] = {}

    async def get_many(self, keys: list[str]) -> dict[str, str]:
        return {key: self.store[key] for key in keys if key in self.store}

    async def set_many(self, items: dict[str, str], expire_at: int) -> None:
        self.store.update(items)
        self.expiry.update(dict.fromkeys(items, expire_at))


class BrokenStore:
    async def get_many(self, keys: list[str]) -> dict[str, str]:
        raise ConnectionError("redis down")

    async def set_many(self, items: dict[str, str], expire_at: int) -> None:
        raise ConnectionError("redis down")


class ErrorAdapter(StubAdapter):
    """Reports `failing` as a symbol-level error for the 1M (21-day) lookback."""

    def __init__(self, prices: dict[str, dict[str, Any]], failing: str) -> None:
        super().__init__(prices)
        self._failing = failing

    async def get_historical_prices(
        self, symbols: list[str], as_of_date: str, lookback_periods: int
    ) -> dict[str, Any]:
        if symbols == [self._failing] and lookback_periods == 21:
            self.calls.append((symbols, as_of_date, lookback_periods))
            return {"prices": [], "errors": [{"symbol": self._failing, "code": "MISSING_PRICE"}]}
        return await super().get_historical_prices(symbols, as_of_date, lookback_periods)


def cached(store: Any) -> ResponseCache:
    return ResponseCache(store, WeekdayCalendar(), clock=lambda: WRITTEN, jitter=lambda a, b: 0)


def sector_key(symbol: str, period: str) -> str:
    key: str = make_key("sector_summary", "v1", symbol, period, date.today().isoformat())
    return key


async def test_cache_hit_skips_the_adapter() -> None:
    adapter = StubAdapter(PRICES)
    store = FakeStore()
    service = SectorSummaryService(adapter, cache=cached(store))

    first = await service.build_sector_summary(symbols=["XLK", "XLF"], period_codes=["2W"])
    calls = len(adapter.calls)
    second = await service.build_sector_summary(symbols=["XLK", "XLF"], period_codes=["2W"])

    assert calls == 3  # one per symbol: XLK, XLF, SPY
    assert len(adapter.calls) == calls  # second request served from the cache
    assert second == first
    assert set(store.store) == {sector_key(s, "2W") for s in ("XLK", "XLF", "SPY")}
    # Written 10:00 -> expires at noon the same day.
    noon = int(datetime(2026, 12, 16, 12, 0, tzinfo=MARKET_TZ).timestamp())
    assert set(store.expiry.values()) == {noon}


async def test_partial_hit_fetches_only_misses_and_reranks() -> None:
    adapter = StubAdapter(PRICES)
    store = FakeStore()
    service = SectorSummaryService(adapter, cache=cached(store))

    await service.build_sector_summary(symbols=["XLK"], period_codes=["2W"])
    adapter.calls.clear()
    result = await service.build_sector_summary(symbols=["XLK", "XLF"], period_codes=["2W"])

    assert [call[0] for call in adapter.calls] == [["XLF"]]
    # Ranks are computed per request, across the symbols it asks for.
    assert sorted(item["ranking"]["relativeStrengthRank"] for item in result["sectors"]) == [1, 2]


async def test_key_is_per_period() -> None:
    adapter = StubAdapter(PRICES)
    store = FakeStore()
    service = SectorSummaryService(adapter, cache=cached(store))

    await service.build_sector_summary(symbols=["XLK"], period_codes=["2W"])
    adapter.calls.clear()
    await service.build_sector_summary(symbols=["XLK"], period_codes=["2W", "1M"])

    assert [call[0] for call in adapter.calls] == [["XLK"], ["SPY"]]  # only 1M missed
    assert sector_key("XLK", "1M") in store.store


async def test_symbol_errors_are_not_cached() -> None:
    adapter = ErrorAdapter(PRICES, failing="XLF")
    store = FakeStore()
    service = SectorSummaryService(adapter, cache=cached(store))

    periods = ["2W", "1M"]

    result = await service.build_sector_summary(symbols=["XLK", "XLF"], period_codes=periods)

    assert result["errors"] == [{"symbol": "XLF", "code": "MISSING_PRICE"}]
    assert sector_key("XLF", "1M") not in store.store
    assert {sector_key("XLF", "2W"), sector_key("XLK", "1M")} <= set(store.store)
    adapter.calls.clear()
    await service.build_sector_summary(symbols=["XLK", "XLF"], period_codes=periods)
    assert [call[0] for call in adapter.calls] == [["XLF"]]  # retried, not served stale


async def test_store_failure_falls_back_to_live() -> None:
    adapter = StubAdapter(PRICES)
    service = SectorSummaryService(adapter, cache=cached(BrokenStore()))

    result = await service.build_sector_summary(symbols=["XLK"], period_codes=["2W"])

    assert result["sectors"][0]["symbol"] == "XLK"
    assert len(adapter.calls) == 2


async def test_switch_off_bypasses_the_cache() -> None:
    client = MagicMock()
    client.mget = AsyncMock(return_value=[])
    adapter = StubAdapter(PRICES)
    store = RedisCache(client, CacheSwitch(enabled=False))
    service = SectorSummaryService(adapter, cache=cached(store))

    await service.build_sector_summary(symbols=["XLK"], period_codes=["2W"])
    await service.build_sector_summary(symbols=["XLK"], period_codes=["2W"])

    assert len(adapter.calls) == 4
    client.mget.assert_not_awaited()
    client.pipeline.assert_not_called()


class MissingAdapter(StubAdapter):
    """Reports every symbol in `missing` as a symbol-level error, in every period."""

    def __init__(self, prices: dict[str, dict[str, Any]], missing: set[str]) -> None:
        super().__init__(prices)
        self._missing = missing

    async def get_historical_prices(
        self, symbols: list[str], as_of_date: str, lookback_periods: int
    ) -> dict[str, Any]:
        if set(symbols) <= self._missing:
            return {
                "prices": [],
                "errors": [{"symbol": s, "code": "SYMBOL_NOT_FOUND"} for s in symbols],
            }
        return await super().get_historical_prices(symbols, as_of_date, lookback_periods)


@pytest.mark.parametrize("periods", [["2W"], ["2W", "1M"]])
async def test_symbol_missing_in_every_period_is_reported_not_crashed(periods: list[str]) -> None:
    service = SectorSummaryService(MissingAdapter(PRICES, missing={"XLF"}))

    result = await service.build_sector_summary(symbols=["XLK", "XLF"], period_codes=periods)

    assert [sector["symbol"] for sector in result["sectors"]] == ["XLK"]
    assert result["status"] == "PARTIAL_SUCCESS"
    assert result["requestedSectorCount"] == 2
    assert result["successfulSectorCount"] == 1
    assert result["failedSectorCount"] == 1
    assert {error["symbol"] for error in result["errors"]} == {"XLF"}


async def test_every_symbol_missing_returns_failed() -> None:
    service = SectorSummaryService(MissingAdapter(PRICES, missing={"XLK", "XLF"}))

    result = await service.build_sector_summary(symbols=["XLK", "XLF"], period_codes=["2W"])

    assert result["sectors"] == []
    assert result["status"] == "FAILED"
    assert result["successfulSectorCount"] == 0
    assert result["failedSectorCount"] == 2
