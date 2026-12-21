"""Technical analysis: price-history insights such as relative strength vs a benchmark.

get_relative_strength(symbols, benchmark="SPY", periods=None) compares each
stock's return with the benchmark's over the same trading sessions:

- excessReturnPct: stock return % minus benchmark return % (percentage points)
- rsRatio: (1 + stock return) / (1 + benchmark return); above 1 = outperforming

The benchmark's trading days set each period's start and end dates; a stock
uses its last close on or before those dates. Raw dividend-adjusted closes are
cached per symbol + fetch window + as-of date, so any benchmark/period mix
reuses them (key mi:technical_adj_close:v1:{SYMBOL}:{WINDOW_DAYS}:{AS_OF}).
"""

from __future__ import annotations

import asyncio
import math
from bisect import bisect_right
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from ..cache.calendar import MARKET_TZ
from ..cache.helper import ResponseCache, make_key, run_cached
from ..cache.policies import POLICIES
from ..interfaces.adapters import TechnicalAdapter
from ..providers.common.exceptions import ProviderError
from .batch_result_handler import collect_batch, normalize_symbols, translate_provider_error
from .exceptions import MarketDataError
from .relative_strength import excess_return_pct, return_pct, rs_ratio

# Trading sessions per period code; same counts as the sector summary service.
# YTD is left out until it is defined from the prior year's last close.
TECHNICAL_PERIODS: dict[str, int] = {
    "1D": 1,
    "2W": 10,
    "1M": 21,
    "3M": 63,
    "6M": 126,
    "1Y": 252,
    "3Y": 756,
    "5Y": 1260,
}
DEFAULT_PERIODS: tuple[str, ...] = ("2W", "1M", "3M", "6M", "1Y")
DEFAULT_BENCHMARK = "SPY"
CACHE_NAMESPACE = "technical_adj_close"
CACHE_VERSION = "v1"


@dataclass(frozen=True)
class _Bar:
    day: date
    close: Decimal


def _parse_periods(periods: str | Sequence[str] | None) -> list[str]:
    if periods is None:
        return list(DEFAULT_PERIODS)
    items = periods.split(",") if isinstance(periods, str) else list(periods)
    codes: list[str] = []
    for item in items:
        code = item.strip().upper() if isinstance(item, str) else ""
        if code not in TECHNICAL_PERIODS:
            raise MarketDataError(
                f"Unsupported period: {item!r}. Use {', '.join(TECHNICAL_PERIODS)}.",
                "BAD_REQUEST",
                retryable=False,
            )
        if code not in codes:
            codes.append(code)
    if not codes:
        raise MarketDataError("Provide at least one period.", "BAD_REQUEST", retryable=False)
    return codes


def window_days(periods: Sequence[str]) -> int:
    """Calendar days to fetch so the longest period has enough sessions."""
    sessions = max(TECHNICAL_PERIODS[code] for code in periods)
    return math.ceil(sessions * 1.5) + 14


def _to_bars(rows: Any, as_of: date) -> list[_Bar]:
    """Normalize provider rows (or cached [date, close] pairs) to ascending bars."""
    bars: dict[date, _Bar] = {}
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict):
            raw_day, raw_close = row.get("date"), row.get("adjClose")
        elif isinstance(row, list) and len(row) == 2:
            raw_day, raw_close = row
        else:
            continue
        try:
            day = date.fromisoformat(str(raw_day)[:10])
            close = Decimal(str(raw_close))
        except (ValueError, InvalidOperation):
            continue
        if raw_close is None or not close.is_finite() or day > as_of:
            continue
        bars[day] = _Bar(day, close)
    return [bars[day] for day in sorted(bars)]


def _last_on_or_before(bars: list[_Bar], days: list[date], target: date) -> _Bar | None:
    index = bisect_right(days, target) - 1
    return bars[index] if index >= 0 else None


def _round(value: float | None, places: int = 4) -> float | None:
    return None if value is None else round(value, places)


class TechnicalService:
    """Price-history insights; first method: relative strength vs a benchmark."""

    def __init__(
        self,
        adapter: TechnicalAdapter,
        cache: ResponseCache | None = None,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(MARKET_TZ),
    ) -> None:
        self.adapter = adapter
        self._cache = cache
        self._clock = clock

    async def get_relative_strength(
        self,
        symbols: str | list[str] | None,
        benchmark: str | None = DEFAULT_BENCHMARK,
        periods: str | Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Return excess return and RS ratio per symbol and period vs the benchmark.

        Per-symbol failures are listed in `errors`; a benchmark failure fails the
        whole request, since nothing can be compared without it.
        """
        requested = normalize_symbols(symbols)
        bench = normalize_symbols(benchmark or DEFAULT_BENCHMARK, maximum=1)[0]
        codes = _parse_periods(periods)
        as_of = self._clock().astimezone(MARKET_TZ).date()
        days = window_days(codes)
        from_date = (as_of - timedelta(days=days)).isoformat()

        async def fetch_series(symbol: str) -> list[list[str]]:
            rows = await self.adapter.get_adjusted_prices(symbol, from_date, as_of.isoformat())
            bars = _to_bars(rows, as_of)
            if not bars:
                raise MarketDataError(
                    f"No price history found for {symbol}.", "SYMBOL_NOT_FOUND", retryable=False
                )
            return [[bar.day.isoformat(), str(bar.close)] for bar in bars]

        async def collect(fetch: Callable[[str], Awaitable[Any]]) -> dict[str, Any]:
            # Fetch each symbol at most once per request (the benchmark may also be listed).
            pending: dict[str, asyncio.Future[Any]] = {}

            def once(symbol: str) -> asyncio.Future[Any]:
                if symbol not in pending:
                    pending[symbol] = asyncio.ensure_future(fetch(symbol))
                return pending[symbol]

            try:
                bench_bars = _to_bars(await once(bench), as_of)
            except ProviderError as exc:
                raise translate_provider_error(exc) from None
            bench_periods = self._benchmark_periods(bench, bench_bars, codes)

            async def per_symbol(symbol: str) -> dict[str, Any]:
                bars = _to_bars(await once(symbol), as_of)
                return {
                    "symbol": symbol,
                    "periods": [self._compare(bars, period) for period in bench_periods],
                }

            result = await collect_batch(requested, per_symbol, "relativeStrength")
            return {
                "asOfDate": as_of.isoformat(),
                "benchmark": {
                    "symbol": bench,
                    "periods": [
                        {key: value for key, value in period.items() if not key.startswith("_")}
                        for period in bench_periods
                    ],
                },
                **result,
            }

        items = list(dict.fromkeys([bench, *requested]))
        return await run_cached(
            self._cache,
            POLICIES["TechnicalService.get_relative_strength"],
            items,
            lambda symbol: make_key(
                CACHE_NAMESPACE, CACHE_VERSION, symbol, str(days), as_of.isoformat()
            ),
            fetch_series,
            collect,
        )

    @staticmethod
    def _benchmark_periods(symbol: str, bars: list[_Bar], codes: list[str]) -> list[dict[str, Any]]:
        periods: list[dict[str, Any]] = []
        for code in codes:
            sessions = TECHNICAL_PERIODS[code]
            if len(bars) <= sessions:
                raise MarketDataError(
                    f"Benchmark {symbol} lacks price history for the {code} period.",
                    "BAD_REQUEST",
                    retryable=False,
                )
            start, end = bars[-1 - sessions], bars[-1]
            pct = return_pct(float(end.close), float(start.close))
            periods.append(
                {
                    "period": code,
                    "startDate": start.day.isoformat(),
                    "endDate": end.day.isoformat(),
                    "startPrice": start.close,
                    "endPrice": end.close,
                    "returnPct": _round(pct),
                    "_returnPct": pct,
                }
            )
        return periods

    @staticmethod
    def _compare(bars: list[_Bar], bench: dict[str, Any]) -> dict[str, Any]:
        days = [bar.day for bar in bars]
        start = _last_on_or_before(bars, days, date.fromisoformat(bench["startDate"]))
        end = _last_on_or_before(bars, days, date.fromisoformat(bench["endDate"]))
        record: dict[str, Any] = {
            "period": bench["period"],
            "status": "insufficient_history",
            "startDate": None,
            "endDate": None,
            "startPrice": None,
            "endPrice": None,
            "returnPct": None,
            "excessReturnPct": None,
            "rsRatio": None,
            "outperformedBenchmark": None,
        }
        if start is None or end is None:
            return record
        record.update(
            startDate=start.day.isoformat(),
            endDate=end.day.isoformat(),
            startPrice=start.close,
            endPrice=end.close,
        )
        stock_pct = return_pct(float(end.close), float(start.close))
        bench_pct = bench["_returnPct"]
        if stock_pct is None or bench_pct is None:
            record["status"] = "not_meaningful"
            return record
        excess = excess_return_pct(stock_pct, bench_pct)
        record.update(
            status="ok",
            returnPct=_round(stock_pct),
            excessReturnPct=_round(excess),
            rsRatio=_round(rs_ratio(stock_pct, bench_pct)),
            outperformedBenchmark=excess > 0,
        )
        return record
