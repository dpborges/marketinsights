"""Response cache: expiry policies, read-through helper, Redis store, service wiring.

Run: uv run pytest tests/sdk/test_cache.py --no-cov -q
"""

from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from mi_sdk.cache import (
    MARKET_TZ,
    POLICIES,
    PRE_OPEN,
    CacheSwitch,
    EndOfDayPolicy,
    FixedPolicy,
    MiddayThenEndOfDayPolicy,
    RedisCache,
    ResponseCache,
    RollingPolicy,
    ScheduledPolicy,
    WeekdayCalendar,
    XNYSCalendar,
    dumps,
    expiry_ts,
    make_key,
)
from mi_sdk.interfaces.adapters import AnalystAdapter, CompanyAdapter, EarningsAdapter
from mi_sdk.metrics import get_fmp_meter
from mi_sdk.services import AnalystService
from mi_sdk.services.batch_result_handler import collect_batch
from mi_sdk.services.company_service import CompanyService
from mi_sdk.services.earnings_service import EarningsService
from mi_sdk.services.exceptions import MarketDataError

ROLLING = RollingPolicy(ttl_seconds=90, jitter_seconds=0)
ANALYST = ScheduledPolicy(times=(PRE_OPEN, time(12, 0)), jitter_seconds=0)


def ny(
    year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0
) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=MARKET_TZ)


@pytest.fixture(scope="module")
def xnys() -> XNYSCalendar:
    return XNYSCalendar(today=date(2026, 11, 1))


# ---------- expiry policies (2026-12-16 is a Wednesday) ----------
@pytest.mark.parametrize(
    "written,expected",
    [
        (ny(2026, 12, 16, 9, 28, 50), ny(2026, 12, 16, 9, 29)),
        (ny(2026, 12, 16, 9, 29, 30), ny(2026, 12, 16, 9, 31)),
        (ny(2026, 12, 16, 11, 0), ny(2026, 12, 16, 11, 1, 30)),
        (ny(2026, 12, 16, 15, 59, 30), ny(2026, 12, 16, 16, 1)),
        (ny(2026, 12, 16, 16, 5), ny(2026, 12, 17, 9, 29)),
        (ny(2026, 12, 18, 16, 5), ny(2026, 12, 21, 9, 29)),  # Friday -> Monday
        (ny(2026, 12, 19, 12, 0), ny(2026, 12, 21, 9, 29)),  # Saturday
    ],
)
def test_rolling_policy(xnys: XNYSCalendar, written: datetime, expected: datetime) -> None:
    assert ROLLING.expires_at(written, xnys) == expected


@pytest.mark.parametrize(
    "written,expected",
    [
        (ny(2026, 12, 16, 9, 28), ny(2026, 12, 16, 9, 29)),
        (ny(2026, 12, 16, 10, 0), ny(2026, 12, 16, 12, 0)),
        (ny(2026, 12, 16, 12, 30), ny(2026, 12, 17, 9, 29)),
        (ny(2026, 12, 18, 12, 30), ny(2026, 12, 21, 9, 29)),
    ],
)
def test_scheduled_policy(xnys: XNYSCalendar, written: datetime, expected: datetime) -> None:
    assert ANALYST.expires_at(written, xnys) == expected


def test_holiday_is_skipped(xnys: XNYSCalendar) -> None:
    # 2026-12-24 is a half day; 2026-12-25 is a holiday.
    assert not xnys.is_trading_day(date(2026, 12, 25))
    assert ROLLING.expires_at(ny(2026, 12, 24, 16, 0), xnys) == ny(2026, 12, 28, 9, 29)
    assert ANALYST.expires_at(ny(2026, 12, 24, 12, 30), xnys) == ny(2026, 12, 28, 9, 29)


def test_half_day_window_ends_at_early_close(xnys: XNYSCalendar) -> None:
    # Day after Thanksgiving closes at 13:00.
    assert xnys.close_time(date(2026, 11, 27)) == time(13, 0)
    assert ROLLING.expires_at(ny(2026, 11, 27, 12, 59), xnys) == ny(2026, 11, 27, 13, 0, 30)
    assert ROLLING.expires_at(ny(2026, 11, 27, 13, 5), xnys) == ny(2026, 11, 30, 9, 29)


def test_dst_change(xnys: XNYSCalendar) -> None:
    # DST ends 2026-11-01: 09:29 New York is 14:29 UTC afterwards (13:29 UTC before).
    expires = ROLLING.expires_at(datetime(2026, 10, 30, 21, 0, tzinfo=timezone.utc), xnys)
    assert expires == ny(2026, 11, 2, 9, 29)
    assert expires.astimezone(timezone.utc).hour == 14


def test_utc_input_and_naive_rejected(xnys: XNYSCalendar) -> None:
    utc = datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc)  # 10:00 New York
    assert ROLLING.expires_at(utc, xnys) == ny(2026, 12, 16, 10, 1, 30)
    with pytest.raises(ValueError):
        ROLLING.expires_at(datetime(2026, 12, 16, 10, 0), xnys)


def test_fixed_policy_ignores_calendar() -> None:
    policy = FixedPolicy(ttl_seconds=10800)
    assert policy.expires_at(ny(2026, 12, 19, 22, 0), WeekdayCalendar()) == ny(2026, 12, 20, 1, 0)


@pytest.mark.parametrize(
    "written,expected",
    [
        (ny(2026, 12, 16, 15, 0), ny(2026, 12, 17)),  # weekday afternoon
        (ny(2026, 12, 16, 0, 0), ny(2026, 12, 17)),  # exactly midnight -> the next one
        (ny(2026, 12, 18, 23, 59), ny(2026, 12, 19)),  # Friday night -> Saturday 00:00
        (ny(2026, 12, 19, 10, 0), ny(2026, 12, 20)),  # weekends too: no calendar
        (ny(2026, 3, 8, 1, 30), ny(2026, 3, 9)),  # DST starts 2026-03-08
        (ny(2026, 11, 1, 1, 30), ny(2026, 11, 2)),  # DST ends 2026-11-01
    ],
)
def test_end_of_day_policy(xnys: XNYSCalendar, written: datetime, expected: datetime) -> None:
    expires = EndOfDayPolicy(jitter_seconds=0).expires_at(written, xnys)
    assert expires == expected
    assert expires.astimezone(MARKET_TZ).time() == time(0)


@pytest.mark.parametrize(
    "written,expected",
    [
        (ny(2026, 12, 16, 0, 1), ny(2026, 12, 16, 12, 0)),
        (ny(2026, 12, 16, 8, 0), ny(2026, 12, 16, 12, 0)),
        (ny(2026, 12, 16, 10, 30), ny(2026, 12, 16, 12, 0)),  # 10:00-12:00 -> noon
        (ny(2026, 12, 16, 11, 59, 59), ny(2026, 12, 16, 12, 0)),
        (ny(2026, 12, 16, 12, 0), ny(2026, 12, 17)),
        (ny(2026, 12, 16, 15, 0), ny(2026, 12, 17)),
        (ny(2026, 12, 19, 9, 0), ny(2026, 12, 19, 12, 0)),  # Saturday: same rule
    ],
)
def test_midday_then_end_of_day_policy(
    xnys: XNYSCalendar, written: datetime, expected: datetime
) -> None:
    assert MiddayThenEndOfDayPolicy(jitter_seconds=0).expires_at(written, xnys) == expected


def test_outside_calendar_range_falls_back_to_weekdays(xnys: XNYSCalendar) -> None:
    assert xnys.is_trading_day(date(2035, 1, 2))
    assert not xnys.is_trading_day(date(2035, 1, 6))  # Saturday


def test_expiry_ts_adds_jitter_within_bounds(xnys: XNYSCalendar) -> None:
    written = ny(2026, 12, 16, 16, 5)
    base = int(ny(2026, 12, 17, 9, 29).timestamp())
    assert expiry_ts(ROLLING, written, xnys, lambda low, high: high) == base
    jittered = ScheduledPolicy(times=(PRE_OPEN,))
    assert expiry_ts(jittered, written, xnys, lambda low, high: high) == base + 30
    assert jittered.jitter_seconds < 60  # 09:29 expiry still lands before the open


def test_registry_has_every_service() -> None:
    assert set(POLICIES) == {
        "AnalystService",
        "CalculationService.get_stop_loss",
        "CalculationService.get_risk_reward",
        "CompanyService.get_profile",
        "CompanyService.get_summary",
        "CompanyService.get_price_quote",
        "SectorSummaryService",
        "EarningsService.get_quarterly_earnings_growth",
        "EarningsService.get_yoy_growth_score",
        "EarningsService.get_actual_vs_estimates",
        "EarningsService.get_surprise_summary",
        "TechnicalService.get_relative_strength",
        "TechnicalService.get_volume_analysis",
        "TechnicalService.get_rsi",
    }
    assert POLICIES["AnalystService"] == EndOfDayPolicy()
    assert POLICIES["CompanyService.get_profile"] == RollingPolicy(ttl_seconds=300)
    assert POLICIES["CompanyService.get_summary"] == RollingPolicy(ttl_seconds=90)
    assert POLICIES["CompanyService.get_price_quote"] == RollingPolicy(ttl_seconds=30)
    assert POLICIES["CalculationService.get_stop_loss"] == RollingPolicy(ttl_seconds=90)
    assert POLICIES["CalculationService.get_risk_reward"] == RollingPolicy(ttl_seconds=90)
    assert POLICIES["SectorSummaryService"] == MiddayThenEndOfDayPolicy()
    assert POLICIES["EarningsService.get_quarterly_earnings_growth"] == EndOfDayPolicy()
    assert POLICIES["EarningsService.get_yoy_growth_score"] == EndOfDayPolicy()
    assert POLICIES["EarningsService.get_actual_vs_estimates"] == FixedPolicy(ttl_seconds=3600)
    assert POLICIES["EarningsService.get_surprise_summary"] == EndOfDayPolicy()
    assert POLICIES["TechnicalService.get_relative_strength"] == EndOfDayPolicy()
    assert POLICIES["TechnicalService.get_volume_analysis"] == EndOfDayPolicy()
    assert POLICIES["TechnicalService.get_rsi"] == EndOfDayPolicy()


# ---------- keys and serialization ----------
def test_make_key() -> None:
    assert (
        make_key("stop_loss", "v1", "aapl", "MEDIUM,SHORT") == "mi:stop_loss:v1:AAPL:MEDIUM,SHORT"
    )
    assert make_key("company_summary", "v1", "IBM") == "mi:company_summary:v1:IBM"


def test_dumps_decimal_and_utc() -> None:
    value = {"price": Decimal("189.10"), "at": datetime(2026, 12, 16, 9, 30, tzinfo=MARKET_TZ)}
    assert dumps(value) == '{"price":"189.10","at":"2026-12-16T14:30:00+00:00"}'
    with pytest.raises(TypeError):
        dumps({"at": datetime(2026, 12, 16)})


# ---------- read-through helper ----------
class FakeCache:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.expiry: dict[str, int] = {}
        self.reads = 0
        self.writes = 0

    async def get_many(self, keys: list[str]) -> dict[str, str]:
        self.reads += 1
        return {key: self.store[key] for key in keys if key in self.store}

    async def set_many(self, items: dict[str, str], expire_at: int) -> None:
        self.writes += 1
        self.store.update(items)
        self.expiry.update(dict.fromkeys(items, expire_at))


NOW = ny(2026, 12, 16, 10, 0)


def response_cache(store: Any) -> ResponseCache:
    return ResponseCache(store, WeekdayCalendar(), clock=lambda: NOW, jitter=lambda a, b: 0)


def key(symbol: str) -> str:
    value: str = make_key("test", "v1", symbol)
    return value


async def run_batch(cache: ResponseCache, symbols: list[str], fetch: Any) -> dict[str, Any]:
    result: dict[str, Any] = await cache.run(
        ROLLING, symbols, key, fetch, lambda f: collect_batch(symbols, f, "companies")
    )
    return result


async def test_batch_warms_single_item() -> None:
    store = FakeCache()
    cache = response_cache(store)
    fetch = AsyncMock(side_effect=lambda symbol: {"symbol": symbol, "price": 1.5})

    first = await run_batch(cache, ["AAPL", "NVDA", "IBM"], fetch)
    assert fetch.await_count == 3
    assert set(store.store) == {key("AAPL"), key("NVDA"), key("IBM")}
    assert set(store.expiry.values()) == {int(ny(2026, 12, 16, 10, 1, 30).timestamp())}
    assert (store.reads, store.writes) == (1, 1)  # one MGET, one pipelined write

    second = await run_batch(cache, ["AAPL"], fetch)
    assert fetch.await_count == 3  # served from cache
    assert second["companies"] == [first["companies"][0]]
    assert second["summary"] == {"requested": 1, "successful": 1, "failed": 0}


async def test_partial_hit_computes_only_misses() -> None:
    store = FakeCache()
    cache = response_cache(store)
    store.store[key("AAPL")] = '{"symbol":"AAPL","price":9.0}'
    fetch = AsyncMock(side_effect=lambda symbol: {"symbol": symbol, "price": 1.0})

    result = await run_batch(cache, ["AAPL", "MSFT"], fetch)
    fetch.assert_awaited_once_with("MSFT")
    assert result["companies"] == [
        {"symbol": "AAPL", "price": 9.0},
        {"symbol": "MSFT", "price": 1.0},
    ]


async def test_cache_hits_and_misses_are_metered() -> None:
    store = FakeCache()
    cache = response_cache(store)
    store.store[key("AAPL")] = '{"symbol":"AAPL","price":9.0}'
    fetch = AsyncMock(side_effect=lambda symbol: {"symbol": symbol, "price": 1.0})
    get_fmp_meter().snapshot_and_reset()

    await run_batch(cache, ["AAPL", "MSFT", "IBM"], fetch)
    counts = get_fmp_meter().snapshot_and_reset()
    assert (counts.cache_hits, counts.cache_misses) == (1, 2)


async def test_errors_are_not_cached() -> None:
    store = FakeCache()
    cache = response_cache(store)

    async def fetch(symbol: str) -> dict[str, Any]:
        if symbol == "BAD":
            raise MarketDataError("nope", "SYMBOL_NOT_FOUND", retryable=False)
        return {"symbol": symbol}

    result = await run_batch(cache, ["AAPL", "BAD"], fetch)
    assert result["summary"]["failed"] == 1
    assert set(store.store) == {key("AAPL")}


async def test_store_failure_falls_back_to_live() -> None:
    broken = MagicMock()
    broken.get_many = AsyncMock(side_effect=RuntimeError("down"))
    broken.set_many = AsyncMock(side_effect=RuntimeError("down"))
    fetch = AsyncMock(side_effect=lambda symbol: {"symbol": symbol})
    result = await run_batch(response_cache(broken), ["AAPL"], fetch)
    assert result["companies"] == [{"symbol": "AAPL"}]


async def test_unreadable_entry_is_refetched() -> None:
    store = FakeCache()
    store.store[key("AAPL")] = "{not json"
    fetch = AsyncMock(side_effect=lambda symbol: {"symbol": symbol})
    result = await run_batch(response_cache(store), ["AAPL"], fetch)
    assert result["companies"] == [{"symbol": "AAPL"}]
    fetch.assert_awaited_once()


# ---------- Redis store ----------
def redis_client() -> MagicMock:
    client = MagicMock()
    client.mget = AsyncMock(return_value=["v1", None, b"v3"])
    pipe = MagicMock()
    pipe.execute = AsyncMock(return_value=[True])
    client.pipeline.return_value = pipe
    return client


async def test_redis_cache_reads_and_writes_with_exat() -> None:
    client = redis_client()
    cache = RedisCache(client, CacheSwitch(enabled=True))
    assert await cache.get_many(["a", "b", "c"]) == {"a": "v1", "c": "v3"}
    await cache.set_many({"a": "1", "b": "2"}, expire_at=1_800_000_000)
    pipe = client.pipeline.return_value
    client.pipeline.assert_called_once_with(transaction=False)
    pipe.set.assert_any_call("a", "1", exat=1_800_000_000)
    pipe.set.assert_any_call("b", "2", exat=1_800_000_000)
    pipe.execute.assert_awaited_once()


async def test_redis_cache_switch_off_bypasses_redis() -> None:
    client = redis_client()
    switch = CacheSwitch(enabled=False)
    cache = RedisCache(client, switch)
    assert await cache.get_many(["a"]) == {}
    await cache.set_many({"a": "1"}, expire_at=1)
    client.mget.assert_not_awaited()
    client.pipeline.assert_not_called()
    switch.enable()
    assert await cache.get_many(["a"]) == {"a": "v1"}


async def test_redis_cache_fails_open() -> None:
    client = redis_client()
    client.mget.side_effect = RedisConnectionError("refused")
    client.pipeline.return_value.execute.side_effect = TimeoutError()
    cache = RedisCache(client, CacheSwitch(enabled=True))
    assert await cache.get_many(["a"]) == {}
    await cache.set_many({"a": "1"}, expire_at=1)  # no exception


# ---------- service wiring ----------
async def test_company_summary_cached_per_symbol() -> None:
    store = FakeCache()
    service = CompanyService(AsyncMock(spec=CompanyAdapter), cache=response_cache(store))
    fetch = AsyncMock(side_effect=lambda symbol: {"symbol": symbol, "price": 2.0})
    service._summary = fetch

    await service.get_summary(["aapl", "NVDA"])
    again = await service.get_summary("AAPL")
    assert fetch.await_count == 2
    assert again["companies"] == [{"symbol": "AAPL", "price": 2.0}]
    assert make_key("company_summary", "v1", "AAPL") in store.store


async def test_company_price_quote_cached_per_symbol() -> None:
    store = FakeCache()
    adapter = AsyncMock(spec=CompanyAdapter)
    adapter.get_price_quote.side_effect = lambda symbol: [
        {"symbol": symbol, "price": 232.8, "change": 2.1, "volume": 10}
    ]
    service = CompanyService(adapter, cache=response_cache(store))

    first = await service.get_price_quote(["aapl", "NVDA"])
    again = await service.get_price_quote("AAPL")
    assert adapter.get_price_quote.await_count == 2
    assert first["quotes"][0]["price"] == Decimal("232.8")
    # Decimals are stored as strings in Redis; the service restores them on a hit.
    assert again["quotes"] == [
        {"symbol": "AAPL", "price": Decimal("232.8"), "change": Decimal("2.1"), "volume": 10}
    ]
    assert make_key("company_price_quote", "v1", "AAPL") in store.store
    assert make_key("company_summary", "v1", "AAPL") not in store.store


async def test_company_methods_use_their_own_policies() -> None:
    store = FakeCache()
    adapter = AsyncMock(spec=CompanyAdapter)
    service = CompanyService(adapter, cache=response_cache(store))
    service._profile = AsyncMock(side_effect=lambda symbol: {"symbol": symbol})
    service._summary = AsyncMock(side_effect=lambda symbol: {"symbol": symbol})
    adapter.get_price_quote.side_effect = lambda symbol: [
        {"symbol": symbol, "price": 1, "change": 0, "volume": 1}
    ]

    await service.get_profile("AAPL")
    await service.get_summary("AAPL")
    await service.get_price_quote("AAPL")
    # Written 10:00 Wednesday (in the market window): rolling TTLs 300 / 90 / 30 s.
    base = int(NOW.timestamp())
    assert store.expiry[make_key("company_profile", "v1", "AAPL")] == base + 300
    assert store.expiry[make_key("company_summary", "v1", "AAPL")] == base + 90
    assert store.expiry[make_key("company_price_quote", "v1", "AAPL")] == base + 30


async def test_analyst_consensus_cached_and_errors_not_cached() -> None:
    adapter = AsyncMock(spec=AnalystAdapter)
    counts = {"strongBuy": 2, "buy": 58, "hold": 16, "sell": 3, "strongSell": 0}

    async def consensus(symbol: str) -> dict[str, Any]:
        if symbol == "BAD":
            raise RuntimeError("boom")
        return {"symbol": symbol, "analystConsensus": dict(counts)}

    adapter.get_analyst_consensus.side_effect = consensus
    store = FakeCache()
    service = AnalystService(adapter, cache=response_cache(store))

    first = await service.get_consensus(["NVDA", "BAD"])
    second = await service.get_consensus("NVDA")
    assert adapter.get_analyst_consensus.await_count == 2
    assert second["consensus"] == first["consensus"]
    assert first["errors"][0]["symbol"] == "BAD"
    assert set(store.store) == {make_key("analyst_consensus", "v1", "NVDA")}
    # Analyst policy: end of day -> written 10:00 Wednesday, expires Thursday 00:00.
    midnight = int(ny(2026, 12, 17).timestamp())
    assert store.expiry[make_key("analyst_consensus", "v1", "NVDA")] == midnight


async def test_earnings_rows_cached_per_symbol_and_errors_not_cached() -> None:
    store = FakeCache()
    adapter = AsyncMock(spec=EarningsAdapter)

    async def rows(symbol: str, period: str, limit: int) -> list[dict[str, Any]]:
        if symbol == "BAD":
            return []
        return [
            {"symbol": symbol, "date": f"2026-{12 - i:02d}-30", "growthRevenue": 0.02}
            for i in range(limit)
        ]

    adapter.get_quarterly_earnings.side_effect = rows
    service = EarningsService(adapter, cache=response_cache(store))

    first = await service.get_yoy_growth_score(["IBM", "BAD"])
    again = await service.get_yoy_growth_score("IBM")
    assert adapter.get_quarterly_earnings.await_count == 2  # IBM once, BAD once
    assert first["errors"][0]["symbol"] == "BAD"
    assert again["earningsGrowth"] == first["earningsGrowth"]
    key = make_key("earnings_yoy_score", "v1", "IBM", "quarter", "8")
    assert set(store.store) == {key}
    # End-of-day policy: written 10:00 Wednesday -> Thursday 00:00.
    assert store.expiry[key] == int(ny(2026, 12, 17).timestamp())

    # A different limit is a different provider request, so a different key.
    await service.get_yoy_growth_score("IBM", limit=12)
    assert make_key("earnings_yoy_score", "v1", "IBM", "quarter", "12") in store.store
    await service.get_quarterly_earnings_growth("IBM")
    assert make_key("earnings_quarterly", "v1", "IBM", "quarter", "4") in store.store
    assert adapter.get_quarterly_earnings.await_count == 4


async def test_actual_vs_estimates_share_one_cached_fetch_per_symbol() -> None:
    store = FakeCache()
    adapter = AsyncMock(spec=EarningsAdapter)
    adapter.get_earnings_reports.return_value = [
        {
            "date": "2027-02-25",
            "epsActual": None,
            "epsEstimated": 1.5,
            "revenueActual": None,
            "revenueEstimated": 100,
        },
        {
            "date": "2026-11-19",
            "epsActual": 1.3,
            "epsEstimated": 1.25,
            "revenueActual": 110,
            "revenueEstimated": 100,
        },
        {
            "date": "2026-08-19",
            "epsActual": 1.0,
            "epsEstimated": 1.25,
            "revenueActual": 90,
            "revenueEstimated": 100,
        },
    ]
    service = EarningsService(adapter, cache=response_cache(store))
    one = await service.get_actual_vs_estimates("NVDA", limit=1)
    four = await service.get_actual_vs_estimates("NVDA")
    assert adapter.get_earnings_reports.await_count == 1  # every limit shares one key
    assert [q["overallStatus"] for q in one["actualVsEstimates"][0]["quarters"]] == ["doubleBeat"]
    assert [q["overallStatus"] for q in four["actualVsEstimates"][0]["quarters"]] == [
        "doubleBeat",
        "doubleMiss",
    ]
    key = make_key("earnings_actual_vs_estimates", "v1", "NVDA")
    assert set(store.store) == {key}
    # Fixed one-hour policy: written 10:00 -> expires 11:00 the same day.
    assert store.expiry[key] == int(ny(2026, 12, 16, 11).timestamp())


async def test_surprise_summary_cached_until_midnight_with_decimals_restored() -> None:
    store = FakeCache()
    adapter = AsyncMock(spec=EarningsAdapter)
    adapter.get_earnings_reports.return_value = [
        {
            "date": "2026-11-19",
            "epsActual": 1.3,
            "epsEstimated": 1.25,
            "revenueActual": 110,
            "revenueEstimated": 100,
        },
        {
            "date": "2026-08-19",
            "epsActual": 1.0,
            "epsEstimated": 1.25,
            "revenueActual": 90,
            "revenueEstimated": 100,
        },
    ]
    service = EarningsService(adapter, cache=response_cache(store))
    first = await service.get_surprise_summary("NVDA")
    second = await service.get_surprise_summary("NVDA")
    assert adapter.get_earnings_reports.await_count == 1
    assert second == first
    assert second["surpriseSummary"][0]["latestEpsSurprisePct"] == Decimal("4.00")
    assert isinstance(second["surpriseSummary"][0]["averageEpsSurprisePct"], Decimal)
    summary_key = make_key("earnings_surprise_summary", "v1", "NVDA", "12")
    rows_key = make_key("earnings_actual_vs_estimates", "v1", "NVDA")
    assert set(store.store) == {summary_key, rows_key}
    # Summary: end of day (written 10:00 Wednesday -> Thursday 00:00); rows: 1 hour.
    assert store.expiry[summary_key] == int(ny(2026, 12, 17).timestamp())
    assert store.expiry[rows_key] == int(ny(2026, 12, 16, 11).timestamp())

    # A different limit is a new summary key but reuses the cached rows.
    await service.get_surprise_summary("NVDA", limit=1)
    assert make_key("earnings_surprise_summary", "v1", "NVDA", "1") in store.store
    assert adapter.get_earnings_reports.await_count == 1


# ---------- technical: raw adjusted closes cached per symbol ----------
def _technical_rows(count: int, close: float) -> list[dict[str, Any]]:
    days: list[date] = []
    day = date(2026, 12, 15)
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    return [{"date": d.isoformat(), "adjClose": close} for d in days]


async def test_technical_closes_cached_per_symbol_and_benchmark_shared() -> None:
    from mi_sdk.services.technical_service import TechnicalService, window_days

    data: dict[str, Any] = {
        "SPY": _technical_rows(30, 100.0),
        "NVDA": _technical_rows(30, 50.0),
        "MSFT": _technical_rows(30, 400.0),
        "BAD": [],
    }
    adapter = MagicMock()
    adapter.get_adjusted_prices = AsyncMock(side_effect=lambda symbol, f, t: data[symbol])
    store = FakeCache()
    service = TechnicalService(adapter, cache=response_cache(store), clock=lambda: NOW)

    first = await service.get_relative_strength(["NVDA", "BAD"], periods="1D")
    assert first["errors"][0]["code"] == "SYMBOL_NOT_FOUND"
    days = window_days(["1D"])
    assert set(store.store) == {
        f"mi:technical_adj_close:v1:{symbol}:{days}:2026-12-16" for symbol in ("SPY", "NVDA")
    }  # the BAD error is not cached
    assert adapter.get_adjusted_prices.await_count == 3

    # SPY and NVDA come from the cache; only MSFT (and BAD again) go to the provider.
    second = await service.get_relative_strength(["NVDA", "MSFT", "BAD"], periods="1D")
    assert [c.args[0] for c in adapter.get_adjusted_prices.await_args_list[3:]] == [
        "MSFT",
        "BAD",
    ]
    assert second["relativeStrength"][0] == first["relativeStrength"][0]  # hit == fresh
    assert isinstance(second["benchmark"]["periods"][0]["endPrice"], Decimal)


async def test_volume_rows_cached_per_symbol_and_errors_not_cached() -> None:
    from mi_sdk.services.technical_service import TechnicalService, window_days

    def rows(count: int) -> list[dict[str, Any]]:
        return [
            {"date": r["date"], "close": 10.0, "volume": 1000} for r in _technical_rows(count, 10.0)
        ]

    data: dict[str, Any] = {"NVDA": rows(80), "MSFT": rows(80), "BAD": []}
    adapter = MagicMock()
    adapter.get_daily_prices = AsyncMock(side_effect=lambda symbol, f, t: data[symbol])
    store = FakeCache()
    service = TechnicalService(adapter, cache=response_cache(store), clock=lambda: NOW)

    first = await service.get_volume_analysis(["NVDA", "BAD"], periods="1W", baseline_days=20)
    days = window_days(["1W"], 20)
    assert set(store.store) == {f"mi:technical_daily_volume:v1:NVDA:{days}:2026-12-16"}
    assert first["errors"][0]["code"] == "SYMBOL_NOT_FOUND"

    second = await service.get_volume_analysis(
        ["NVDA", "MSFT", "BAD"], periods="1W", baseline_days=20
    )
    assert [c.args[0] for c in adapter.get_daily_prices.await_args_list] == [
        "NVDA",
        "BAD",
        "MSFT",
        "BAD",
    ]
    assert second["volumeAnalysis"][0] == first["volumeAnalysis"][0]  # hit == fresh


async def test_rsi_closes_cached_per_cutoff_and_shared_by_periods() -> None:
    from datetime import datetime

    from mi_sdk.cache.calendar import MARKET_TZ
    from mi_sdk.services.technical_service import TechnicalService

    data: dict[str, Any] = {"NVDA": _technical_rows(60, 100.0), "BAD": []}
    adapter = MagicMock()
    adapter.get_adjusted_prices = AsyncMock(side_effect=lambda symbol, f, t: data[symbol])
    store = FakeCache()
    clock = {"now": datetime(2026, 12, 16, 10, 0, tzinfo=MARKET_TZ)}
    service = TechnicalService(adapter, cache=response_cache(store), clock=lambda: clock["now"])

    first = await service.get_rsi(["NVDA", "BAD"], period_length=14)
    nine = await service.get_rsi(["NVDA"], period_length=9)
    assert set(store.store) == {"mi:technical_rsi_closes:v1:NVDA:392:2026-12-15"}
    assert first["errors"][0]["code"] == "SYMBOL_NOT_FOUND"
    assert nine["periodLength"] == 9
    assert [c.args[0] for c in adapter.get_adjusted_prices.await_args_list] == ["NVDA", "BAD"]

    clock["now"] = datetime(2026, 12, 16, 16, 30, tzinfo=MARKET_TZ)
    await service.get_rsi(["NVDA"])
    assert "mi:technical_rsi_closes:v1:NVDA:392:2026-12-16" in store.store
    assert adapter.get_adjusted_prices.await_args_list[-1].args[2] == "2026-12-16"
