"""Earnings growth: quarterly income-statement growth by field group, and a YoY growth score.

get_quarterly_earnings_growth(symbols, period="quarter", limit=4, fields="headline")
    -> per symbol {symbol, period, limit, quarters}; each quarter carries
    ANCHOR_FIELDS plus the requested groups' growth fields as Decimal ratios
    rounded half-up to 4 places (0.0525 = +5.25%), None when missing.
get_yoy_growth_score(symbols, period="quarter", limit=8, fields="yoy-growth-score")
    -> per symbol {symbol, date, yoyGrowthScore, yoyGrowthScoreValue,
    revenueTrend, limit}, scored on exactly `limit` quarters (8 to 40).
get_actual_vs_estimates(symbols, period="quarter", limit=4)
    -> per symbol {symbol, period, limit, quarters}: the last `limit` reported
    quarters (1-40) of actual vs. estimated EPS and revenue, with diffs,
    surprises and beat/miss statuses.
get_surprise_summary(symbols, limit=12)
    -> per symbol {symbol, limit, quartersEvaluated, asOfDate, latest/average
    EPS and revenue surprise % (Decimal, 2 places), consecutive EPS/revenue
    beats and streak-capped flags}, computed from get_actual_vs_estimates over
    the last `limit` reported quarters (1-20).
field_groups() -> the anchor fields and every named field group (no I/O).

The data methods accept 1-10 symbols (fetched concurrently) and return
{"earnings" | "earningsGrowth" | "actualVsEstimates" | "surpriseSummary": [...],
"errors": [...], "summary": {...}}.
"""

import math
from collections.abc import Awaitable, Callable, Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from ..cache.helper import ResponseCache, make_key, run_cached
from ..cache.policies import POLICIES
from ..interfaces.adapters import EarningsAdapter
from .batch_result_handler import collect_batch, normalize_symbols
from .earnings_estimates import estimate_record, is_reported, surprise_summary
from .earnings_growth_score import score_growth
from .exceptions import MarketDataError

ANCHOR_FIELDS = ("symbol", "date", "fiscalYear", "period", "reportedCurrency")
ALL_FIELDS = "all"
YOY_GROWTH_SCORE = "yoy-growth-score"
PERIODS = ("quarter",)
MAX_LIMIT = 40
# The score needs 4 quarters for a YoY rate plus more to judge revenue acceleration.
MIN_SCORE_LIMIT = 8
RATIO_PLACES = Decimal("0.0001")
DEFAULT_ESTIMATE_LIMIT = 4
# Room for MAX_LIMIT reported quarters plus the scheduled (unreported) rows FMP lists first.
PROVIDER_ESTIMATE_LIMIT = 50
DEFAULT_SUMMARY_LIMIT = 12
MAX_SUMMARY_LIMIT = 20
SUMMARY_PCT_FIELDS = (
    "latestEpsSurprisePct",
    "latestRevenueSurprisePct",
    "averageEpsSurprisePct",
    "averageRevenueSurprisePct",
)

GROWTH_FIELD_GROUPS: dict[str, tuple[str, ...]] = {
    "headline": (
        "growthRevenue",
        "growthGrossProfit",
        "growthOperatingIncome",
        "growthEBITDA",
        "growthNetIncome",
        "growthEPSDiluted",
        "growthGrossProfitRatio",
    ),
    "margins_and_costs": (
        "growthGrossProfitRatio",
        "growthCostOfRevenue",
        "growthOperatingExpenses",
        "growthCostAndExpenses",
        "growthDepreciationAndAmortization",
    ),
    "opex_drivers": (
        "growthResearchAndDevelopmentExpenses",
        "growthSellingAndMarketingExpenses",
        "growthGeneralAndAdministrativeExpenses",
        "growthOtherExpenses",
    ),
    "profitability_and_tax": (
        "growthEBIT",
        "growthEBITDA",
        "growthOperatingIncome",
        "growthIncomeBeforeTax",
        "growthIncomeTaxExpense",
        "growthNetIncome",
    ),
    "per_share_and_dilution": (
        "growthEPS",
        "growthEPSDiluted",
        "growthWeightedAverageShsOut",
        "growthWeightedAverageShsOutDil",
    ),
    "non_operating_and_adjustments": (
        "growthInterestIncome",
        "growthInterestExpense",
        "growthNetInterestIncome",
        "growthNonOperatingIncomeExcludingInterest",
        "growthTotalOtherIncomeExpensesNet",
        "growthNetIncomeFromContinuingOperations",
        "growthNetIncomeFromDiscontinuedOperations",
        "growthOtherAdjustmentsToNetIncome",
        "growthNetIncomeDeductions",
    ),
}


def _bad_request(message: str) -> MarketDataError:
    return MarketDataError(message, "BAD_REQUEST", retryable=False)


def _parse_period(period: Any, allowed: Sequence[str]) -> str:
    value = period.strip().lower() if isinstance(period, str) else ""
    if value not in allowed:
        raise _bad_request(f"period must be one of: {', '.join(allowed)}.")
    return value


def _parse_limit(limit: Any, minimum: int = 1, maximum: int = MAX_LIMIT) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or not minimum <= limit <= maximum:
        raise _bad_request(f"limit must be an integer from {minimum} to {maximum}.")
    return limit


def _decimal_or_none(value: Any) -> Decimal | None:
    """Restore a cached Decimal (stored as a string)."""
    return None if value is None else Decimal(str(value))


def _ratio(value: Any) -> Decimal | None:
    """Provider growth ratio as a Decimal rounded half-up to 4 places; None if not a number."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return Decimal(str(value)).quantize(RATIO_PLACES, rounding=ROUND_HALF_UP)


def _parse_fields(fields: Any) -> tuple[str, ...]:
    """Growth field names (ordered, unique) for comma-separated group names or "all"."""
    allowed = (*GROWTH_FIELD_GROUPS, ALL_FIELDS)
    names = fields.split(",") if isinstance(fields, str) else fields
    if not isinstance(names, list | tuple):
        names = []
    names = [name.strip().lower() for name in names if isinstance(name, str) and name.strip()]
    unknown = [name for name in names if name not in allowed]
    if not names or unknown:
        raise _bad_request(f"fields must be one or more of: {', '.join(allowed)}.")
    groups = GROWTH_FIELD_GROUPS if ALL_FIELDS in names else names
    selected: dict[str, None] = {}
    for group in groups:
        selected.update(dict.fromkeys(GROWTH_FIELD_GROUPS.get(group, ())))
    return tuple(selected)


class EarningsService:
    """Quarterly earnings growth, a YoY growth score, and actuals vs. estimates."""

    def __init__(self, adapter: EarningsAdapter, cache: ResponseCache | None = None) -> None:
        self.adapter = adapter
        self._cache = cache

    @staticmethod
    def field_groups() -> dict[str, Any]:
        """Anchor fields (always returned) and the fields of every named group."""
        return {
            "anchorFields": list(ANCHOR_FIELDS),
            "fieldGroups": {name: list(fields) for name, fields in GROWTH_FIELD_GROUPS.items()},
        }

    async def get_quarterly_earnings_growth(
        self,
        symbols: str | list[str] | None = None,
        period: str = "quarter",
        limit: int = 4,
        fields: str | list[str] = "headline",
    ) -> dict[str, Any]:
        """Return the latest `limit` quarters per symbol: anchor fields plus requested groups."""
        period = _parse_period(period, PERIODS)
        limit = _parse_limit(limit)
        selected = _parse_fields(fields)
        result = await self._cached_rows(
            "earnings_quarterly",
            "EarningsService.get_quarterly_earnings_growth",
            symbols,
            period,
            limit,
        )
        result["earnings"] = [
            {
                "symbol": record["symbol"],
                "period": period,
                "limit": limit,
                "quarters": [self._quarter(row, selected) for row in record["rows"][:limit]],
            }
            for record in result["earnings"]
        ]
        return result

    async def get_yoy_growth_score(
        self,
        symbols: str | list[str] | None = None,
        period: str = "quarter",
        limit: int = MIN_SCORE_LIMIT,
        fields: str = YOY_GROWTH_SCORE,
    ) -> dict[str, Any]:
        """Score YoY growth per symbol on exactly `limit` quarters (8 to 40).

        Returns one aggregate record per symbol: the newest quarter's date, the
        band name (yoyGrowthScore), its 1-10 value and the revenue trend.
        """
        period = _parse_period(period, PERIODS)
        limit = _parse_limit(limit, minimum=MIN_SCORE_LIMIT)
        if not isinstance(fields, str) or fields.strip().lower() != YOY_GROWTH_SCORE:
            raise _bad_request(f"fields must be {YOY_GROWTH_SCORE}.")
        result = await self._cached_rows(
            "earnings_yoy_score",
            "EarningsService.get_yoy_growth_score",
            symbols,
            period,
            limit,
        )
        scores = []
        for record in result["earnings"]:
            rows = record["rows"]
            growth = score_growth(rows)
            scores.append(
                {
                    "symbol": record["symbol"],
                    "date": rows[0].get("date"),
                    "yoyGrowthScore": growth.band,
                    "yoyGrowthScoreValue": growth.score,
                    "revenueTrend": growth.trend,
                    "limit": limit,
                }
            )
        del result["earnings"]
        return {"earningsGrowth": scores, **result}

    async def get_actual_vs_estimates(
        self,
        symbols: str | list[str] | None = None,
        period: str = "quarter",
        limit: int = DEFAULT_ESTIMATE_LIMIT,
    ) -> dict[str, Any]:
        """Actual vs. estimated EPS and revenue for the newest `limit` reported quarters.

        period is quarter only; limit is 1 to 40 (default 4). Scheduled reports
        that have no actuals yet are skipped.
        """
        period = _parse_period(period, PERIODS)
        limit = _parse_limit(limit)
        requested = normalize_symbols(symbols)

        async def fetch_rows(symbol: str) -> dict[str, Any]:
            payload = await self.adapter.get_earnings_reports(symbol, PROVIDER_ESTIMATE_LIMIT)
            return {"symbol": symbol, "rows": self._valid_rows(symbol, payload)}

        def build(fetch: Callable[[str], Awaitable[dict[str, Any]]]) -> Any:
            async def select(symbol: str) -> dict[str, Any]:
                rows = (await fetch(symbol))["rows"]
                reported = [row for row in rows if is_reported(row)][:limit]
                return {
                    "symbol": symbol,
                    "period": period,
                    "limit": limit,
                    "quarters": [estimate_record(row) for row in reported],
                }

            return collect_batch(requested, select, "actualVsEstimates")

        return await run_cached(
            self._cache,
            POLICIES["EarningsService.get_actual_vs_estimates"],
            requested,
            lambda symbol: make_key("earnings_actual_vs_estimates", "v1", symbol),
            fetch_rows,
            build,
        )

    async def get_surprise_summary(
        self,
        symbols: str | list[str] | None = None,
        limit: int = DEFAULT_SUMMARY_LIMIT,
    ) -> dict[str, Any]:
        """EPS/revenue surprise % (latest and average) and beat streaks per symbol.

        Built on get_actual_vs_estimates over the last `limit` reported quarters
        (1 to 20, default 12). A beat is strictly actual > estimated; an in-line
        quarter or a missing value ends a streak. Summaries are cached until the
        next midnight; the rows underneath keep their own cache.
        """
        limit = _parse_limit(limit, maximum=MAX_SUMMARY_LIMIT)
        requested = normalize_symbols(symbols)

        async def summarize(symbol: str) -> dict[str, Any]:
            result = await self.get_actual_vs_estimates(symbol, limit=limit)
            if result["errors"]:
                error = result["errors"][0]
                raise MarketDataError(error["message"], error["code"], retryable=error["retryable"])
            quarters = result["actualVsEstimates"][0]["quarters"]
            if not quarters:
                raise MarketDataError(
                    f"No reported earnings found for {symbol}.",
                    "SYMBOL_NOT_FOUND",
                    retryable=False,
                )
            return {"symbol": symbol, "limit": limit, **surprise_summary(quarters)}

        result = await run_cached(
            self._cache,
            POLICIES["EarningsService.get_surprise_summary"],
            requested,
            lambda symbol: make_key("earnings_surprise_summary", "v1", symbol, str(limit)),
            summarize,
            lambda cached: collect_batch(requested, cached, "surpriseSummary"),
        )
        # Cache hits store Decimals as strings; restore them so callers always get Decimal.
        for item in result["surpriseSummary"]:
            for field in SUMMARY_PCT_FIELDS:
                item[field] = _decimal_or_none(item.get(field))
        return result

    async def _cached_rows(
        self,
        namespace: str,
        policy_key: str,
        symbols: str | list[str] | None,
        period: str,
        limit: int,
    ) -> dict[str, Any]:
        """Per-symbol provider rows (newest first), cached before field selection."""
        requested = normalize_symbols(symbols)

        async def fetch(symbol: str) -> dict[str, Any]:
            return {"symbol": symbol, "rows": await self._rows(symbol, period, limit)}

        return await run_cached(
            self._cache,
            POLICIES[policy_key],
            requested,
            lambda symbol: make_key(namespace, "v1", symbol, period, str(limit)),
            fetch,
            lambda cached: collect_batch(requested, cached, "earnings"),
        )

    async def _rows(self, symbol: str, period: str, limit: int) -> list[dict[str, Any]]:
        payload = await self.adapter.get_quarterly_earnings(symbol, period, limit)
        return self._valid_rows(symbol, payload)

    @staticmethod
    def _valid_rows(symbol: str, payload: Any) -> list[dict[str, Any]]:
        """Provider rows newest first; empty → SYMBOL_NOT_FOUND, malformed → PROVIDER_ERROR."""
        if isinstance(payload, list) and not payload:
            raise MarketDataError(
                f"No earnings data found for {symbol}.", "SYMBOL_NOT_FOUND", retryable=False
            )
        if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
            raise MarketDataError(
                f"Invalid earnings response for {symbol}.", "PROVIDER_ERROR", retryable=False
            )
        rows = sorted(payload, key=lambda row: str(row.get("date") or ""), reverse=True)
        return [dict(row) for row in rows]

    @staticmethod
    def _quarter(row: dict[str, Any], selected: Sequence[str]) -> dict[str, Any]:
        quarter = {field: row.get(field) for field in ANCHOR_FIELDS}
        quarter.update({field: _ratio(row.get(field)) for field in selected})
        return quarter
