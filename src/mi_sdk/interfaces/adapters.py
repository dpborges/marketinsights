"""Provider adapter interfaces"""

from collections.abc import Sequence
from typing import Any, Protocol

from ..domain.models.sector_performance import SectorPerformanceRequest, SectorPerformanceResponse


class AnalystAdapter(Protocol):
    """Async provider-neutral analyst data boundary."""

    async def get_analyst_consensus(self, symbol: str) -> dict[str, Any]:
        """Return {symbol, analystConsensus: {rating: count}}."""
        ...

    async def get_analyst_targets(self, symbol: str) -> dict[str, Any]:
        """Return {symbol, priceTarget: {high, low, median, consensus}}."""
        ...


class SectorPerformanceAdapter(Protocol):
    """Protocol for sector performance data adapters"""

    async def fetch_sector_performance(
        self, request: SectorPerformanceRequest
    ) -> SectorPerformanceResponse:
        """Fetch sector performance data from the provider"""
        ...


class HistoricalPricingAdapter(Protocol):
    """Async historical pricing boundary used by sector summaries."""

    async def get_historical_prices(
        self, symbols: Sequence[str], as_of_date: str, lookback_periods: int
    ) -> dict[str, Any]:
        """Return adjusted current and lookback prices plus per-symbol errors."""
        ...


class CompanyAdapter(Protocol):
    """Async company boundary returning an array with one full profile, or no match."""

    async def get_profile(self, symbol: str) -> Any:
        """Return raw profile fields, including symbol and companyName."""
        ...

    async def get_price_quote(self, symbol: str) -> Any:
        """Return an array with one {symbol, price, change, volume} quote, or no match."""
        ...

    async def get_historical_pricing(self, symbol: str, from_date: str, to_date: str) -> Any:
        """Return daily price records as an array or a data-wrapped array."""
        ...


class EarningsAdapter(Protocol):
    """Async earnings boundary returning growth rows and report rows, newest first."""

    async def get_quarterly_earnings(
        self, symbol: str, period: str = "quarter", limit: int = 8
    ) -> Any:
        """Return an array of growth rows (symbol, date, fiscalYear, period, growth*), or []."""
        ...

    async def get_earnings_reports(self, symbol: str, limit: int = 50) -> Any:
        """Return report rows (date, epsActual, epsEstimated, revenueActual, ...), or []."""
        ...


class TechnicalAdapter(Protocol):
    """Async price-history boundary for technical calculations."""

    async def get_adjusted_prices(self, symbol: str, from_date: str, to_date: str) -> Any:
        """Return dividend-adjusted daily rows (date, adjClose, ...), newest first, or []."""
        ...

    async def get_daily_prices(self, symbol: str, from_date: str, to_date: str) -> Any:
        """Return daily OHLCV rows (date, close, volume, ...), newest first, or []."""
        ...
