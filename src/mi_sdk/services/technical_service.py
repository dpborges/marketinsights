"""Technical analysis: price-history insights such as relative strength vs a benchmark.

get_relative_strength(symbols, benchmark="SPY", periods=None) compares each
stock's return with the benchmark's over the same trading sessions:

- excessReturnPct: stock return % minus benchmark return % (percentage points)
- rsRatio: (1 + stock return) / (1 + benchmark return); above 1 = outperforming

The benchmark's trading days set each period's start and end dates; a stock
uses its last close on or before those dates. Raw dividend-adjusted closes are
cached per symbol + fetch window + as-of date, so any benchmark/period mix
reuses them (key mi:technical_adj_close:v1:{SYMBOL}:{WINDOW_DAYS}:{AS_OF}).

get_volume_analysis(symbols, periods=None, baseline_days=50) compares each
period's volume with the `baseline_days` sessions just before it, adds On-Balance
Volume and price trends, and combines them into a signal (see
volume_calculations.py). Raw daily close + volume rows from historical-price-eod/full
are cached per symbol (key mi:technical_daily_volume:v1:{SYMBOL}:{WINDOW_DAYS}:{AS_OF}).

get_rsi(symbols, period_length=14, timeframe="1day") computes Wilder RSI from
dividend-adjusted daily closes of completed sessions only (today's bar counts
after 16:15 ET). Closes are cached per symbol + fixed window + cutoff date
(key mi:technical_rsi_closes:v1:{SYMBOL}:{WINDOW_DAYS}:{CUTOFF}), so every
period length reuses one fetch (see rsi_calculations.py).
"""

from __future__ import annotations

import asyncio
import math
from bisect import bisect_right
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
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
from .rsi_calculations import (
    OVERBOUGHT_ABOVE,
    OVERSOLD_BELOW,
    momentum,
    rsi_trend,
    wilder_rsi,
    zone,
)
from .volume_calculations import analyze_window

# Trading sessions per period code; same counts as the sector summary service.
# YTD is left out until it is defined from the prior year's last close.
TECHNICAL_PERIODS: dict[str, int] = {
    "1D": 1,
    "1W": 5,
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

VOLUME_PERIODS: tuple[str, ...] = ("1W", "2W", "1M", "3M", "6M")
DEFAULT_VOLUME_PERIODS: tuple[str, ...] = ("1W", "2W", "1M")
DEFAULT_BASELINE_DAYS = 50
MIN_BASELINE_DAYS = 10
MAX_BASELINE_DAYS = 200
VOLUME_CACHE_NAMESPACE = "technical_daily_volume"

DEFAULT_RSI_PERIOD = 14
MIN_RSI_PERIOD = 2
MAX_RSI_PERIOD = 50
RSI_TIMEFRAMES = ("1day",)
RSI_HISTORY_SESSIONS = 10
SESSION_FINAL_AT = time(16, 15)  # ET; FMP's daily bar is treated as final after this
RSI_CACHE_NAMESPACE = "technical_rsi_closes"


def normalize_timeframe(value: str | None) -> str:
    """Daily only: accept 1day, 1d or 1 (case-insensitive)."""
    text = (value or "1day").strip().lower()
    if text in {"1day", "1d", "1"}:
        return "1day"
    raise MarketDataError(
        f"Unsupported timeframe: {value!r}. Use {', '.join(RSI_TIMEFRAMES)}.",
        "BAD_REQUEST",
        retryable=False,
    )


@dataclass(frozen=True)
class _Bar:
    day: date
    close: Decimal


def _parse_periods(
    periods: str | Sequence[str] | None,
    allowed: Sequence[str] = tuple(TECHNICAL_PERIODS),
    default: Sequence[str] = DEFAULT_PERIODS,
) -> list[str]:
    if periods is None:
        return list(default)
    items = periods.split(",") if isinstance(periods, str) else list(periods)
    codes: list[str] = []
    for item in items:
        code = item.strip().upper() if isinstance(item, str) else ""
        if code not in allowed:
            raise MarketDataError(
                f"Unsupported period: {item!r}. Use {', '.join(allowed)}.",
                "BAD_REQUEST",
                retryable=False,
            )
        if code not in codes:
            codes.append(code)
    if not codes:
        raise MarketDataError("Provide at least one period.", "BAD_REQUEST", retryable=False)
    return codes


def window_days(periods: Sequence[str], extra_sessions: int = 0) -> int:
    """Calendar days to fetch so the longest period (plus extra sessions) is covered."""
    sessions = max(TECHNICAL_PERIODS[code] for code in periods) + extra_sessions
    return math.ceil(sessions * 1.5) + 14


def _to_volume_rows(rows: Any, as_of: date) -> list[tuple[date, Decimal, int | None]]:
    """Normalize provider rows or cached [date, close, volume] lists, ascending by date."""
    found: dict[date, tuple[date, Decimal, int | None]] = {}
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict):
            raw_day, raw_close, raw_volume = row.get("date"), row.get("close"), row.get("volume")
        elif isinstance(row, list) and len(row) == 3:
            raw_day, raw_close, raw_volume = row
        else:
            continue
        try:
            day = date.fromisoformat(str(raw_day)[:10])
            close = Decimal(str(raw_close))
        except (ValueError, InvalidOperation):
            continue
        if raw_close is None or not close.is_finite() or day > as_of:
            continue
        volume: int | None
        try:
            volume = None if raw_volume is None else int(Decimal(str(raw_volume)))
        except (ValueError, InvalidOperation):
            volume = None
        found[day] = (day, close, volume)
    return [found[day] for day in sorted(found)]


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
    """Price-history insights: relative strength vs a benchmark and volume analysis."""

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

    async def get_volume_analysis(
        self,
        symbols: str | list[str] | None,
        periods: str | Sequence[str] | None = None,
        baseline_days: int = DEFAULT_BASELINE_DAYS,
    ) -> dict[str, Any]:
        """Return relative volume, OBV, price trend and a volume signal per symbol and period.

        Each period P (its last n sessions) is compared with the `baseline_days`
        sessions immediately before it. Per-symbol failures are listed in `errors`.
        """
        requested = normalize_symbols(symbols)
        codes = _parse_periods(periods, VOLUME_PERIODS, DEFAULT_VOLUME_PERIODS)
        if (
            isinstance(baseline_days, bool)
            or not isinstance(baseline_days, int)
            or not MIN_BASELINE_DAYS <= baseline_days <= MAX_BASELINE_DAYS
        ):
            raise MarketDataError(
                f"baseline_days must be an integer from {MIN_BASELINE_DAYS} to "
                f"{MAX_BASELINE_DAYS}.",
                "BAD_REQUEST",
                retryable=False,
            )
        as_of = self._clock().astimezone(MARKET_TZ).date()
        days = window_days(codes, extra_sessions=baseline_days)
        from_date = (as_of - timedelta(days=days)).isoformat()

        async def fetch_rows(symbol: str) -> list[list[Any]]:
            payload = await self.adapter.get_daily_prices(symbol, from_date, as_of.isoformat())
            rows = _to_volume_rows(payload, as_of)
            if not rows:
                raise MarketDataError(
                    f"No price history found for {symbol}.", "SYMBOL_NOT_FOUND", retryable=False
                )
            return [[day.isoformat(), str(close), volume] for day, close, volume in rows]

        async def collect(fetch: Callable[[str], Awaitable[Any]]) -> dict[str, Any]:
            async def per_symbol(symbol: str) -> dict[str, Any]:
                rows = _to_volume_rows(await fetch(symbol), as_of)
                dates = [row[0] for row in rows]
                closes = [row[1] for row in rows]
                volumes = [row[2] for row in rows]
                return {
                    "symbol": symbol,
                    "periods": [
                        {
                            "period": code,
                            **analyze_window(
                                dates, closes, volumes, TECHNICAL_PERIODS[code], baseline_days
                            ),
                        }
                        for code in codes
                    ],
                }

            result = await collect_batch(requested, per_symbol, "volumeAnalysis")
            return {"asOfDate": as_of.isoformat(), "baselineDays": baseline_days, **result}

        return await run_cached(
            self._cache,
            POLICIES["TechnicalService.get_volume_analysis"],
            requested,
            lambda symbol: make_key(
                VOLUME_CACHE_NAMESPACE, CACHE_VERSION, symbol, str(days), as_of.isoformat()
            ),
            fetch_rows,
            collect,
        )

    async def get_rsi(
        self,
        symbols: str | list[str] | None,
        period_length: int = DEFAULT_RSI_PERIOD,
        timeframe: str | None = "1day",
    ) -> dict[str, Any]:
        """Return Wilder RSI, zone, momentum and trend per symbol (completed sessions only)."""
        requested = normalize_symbols(symbols)
        if (
            isinstance(period_length, bool)
            or not isinstance(period_length, int)
            or not MIN_RSI_PERIOD <= period_length <= MAX_RSI_PERIOD
        ):
            raise MarketDataError(
                f"period_length must be an integer from {MIN_RSI_PERIOD} to {MAX_RSI_PERIOD}.",
                "BAD_REQUEST",
                retryable=False,
            )
        frame = normalize_timeframe(timeframe)
        now = self._clock().astimezone(MARKET_TZ)
        cutoff = now.date() if now.time() >= SESSION_FINAL_AT else now.date() - timedelta(days=1)
        days = window_days(["1Y"])
        from_date = (cutoff - timedelta(days=days)).isoformat()

        async def fetch_series(symbol: str) -> list[list[str]]:
            rows = await self.adapter.get_adjusted_prices(symbol, from_date, cutoff.isoformat())
            bars = _to_bars(rows, cutoff)
            if not bars:
                raise MarketDataError(
                    f"No price history found for {symbol}.", "SYMBOL_NOT_FOUND", retryable=False
                )
            return [[bar.day.isoformat(), str(bar.close)] for bar in bars]

        async def collect(fetch: Callable[[str], Awaitable[Any]]) -> dict[str, Any]:
            async def per_symbol(symbol: str) -> dict[str, Any]:
                bars = _to_bars(await fetch(symbol), cutoff)
                return self._rsi_record(symbol, bars, period_length)

            result = await collect_batch(requested, per_symbol, "rsi")
            return {
                "asOfDate": cutoff.isoformat(),
                "periodLength": period_length,
                "timeframe": frame,
                **result,
            }

        return await run_cached(
            self._cache,
            POLICIES["TechnicalService.get_rsi"],
            requested,
            lambda symbol: make_key(
                RSI_CACHE_NAMESPACE, CACHE_VERSION, symbol, str(days), cutoff.isoformat()
            ),
            fetch_series,
            collect,
        )

    @staticmethod
    def _rsi_record(symbol: str, bars: list[_Bar], period_length: int) -> dict[str, Any]:
        closes = [float(bar.close) for bar in bars]
        values = wilder_rsi(closes, period_length)
        record: dict[str, Any] = {
            "symbol": symbol,
            "status": "ok",
            "date": bars[-1].day.isoformat() if bars else None,
            "close": bars[-1].close if bars else None,
            "rsi": None,
            "previousRsi": None,
            "rsiChange": None,
            "rsiTrend": None,
            "zone": None,
            "momentum": None,
            "overbought": None,
            "oversold": None,
            "history": [],
        }
        if len(closes) < period_length + 2:
            record["status"] = "insufficient_history"
            return record
        current, previous = values[-1], values[-2]
        if current is None:
            record["status"] = "not_meaningful"
            return record
        record.update(
            rsi=round(current, 2),
            previousRsi=_round(previous, 2),
            rsiChange=None if previous is None else round(current - previous, 2),
            rsiTrend=rsi_trend(current, previous),
            zone=zone(current),
            momentum=momentum(current),
            overbought=current > OVERBOUGHT_ABOVE,
            oversold=current < OVERSOLD_BELOW,
            history=[
                {"date": bar.day.isoformat(), "close": bar.close, "rsi": _round(value, 2)}
                for bar, value in zip(
                    bars[-RSI_HISTORY_SESSIONS:], values[-RSI_HISTORY_SESSIONS:], strict=True
                )
            ],
        )
        return record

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
