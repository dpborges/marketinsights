"""Asynchronous market data retrieval with synchronous stop-loss and risk-reward calculations."""

import asyncio
import hashlib
from collections.abc import Callable
from datetime import date
from decimal import Decimal, InvalidOperation
from math import isfinite
from typing import Any, Protocol

from ..cache.helper import ResponseCache, make_key, run_cached
from ..cache.policies import POLICIES
from ..config.stop_loss_settings import StopLossSettings
from ..domain.models.risk_reward import CompanyRiskReward
from ..domain.models.stop_loss import (
    CompanyStopLoss,
    HorizonStopLoss,
    InvestmentHorizon,
    StopLoss,
    Support,
    Volatility,
)
from .batch_result_handler import collect_batch, normalize_symbols
from .company_service import CompanyService
from .exceptions import MarketDataError
from .risk_reward_calculations import calculate_risk_reward
from .stop_loss_calculations import (
    calculate_atr,
    calculation_error,
    find_swing_lows,
    parse_bars,
    select_support,
    weekly_bars,
)


class CompanyPricing(Protocol):
    async def get_summary(self, symbols: str | list[str] | None = None) -> dict[str, Any]: ...

    async def get_price_quote(self, symbols: str | list[str] | None = None) -> dict[str, Any]: ...

    async def get_historical_pricing(
        self,
        symbol: str,
        from_date: str | None = None,
        to_date: str | None = None,
        lookback_period: str | None = None,
    ) -> dict[str, Any]: ...


class AnalystTargets(Protocol):
    async def get_targets(self, symbols: str | list[str]) -> dict[str, Any]: ...


# AnalystService reports legacy SdkError class names as item error codes.
_ANALYST_ERROR_CODES: dict[str, tuple[str, bool]] = {
    "SymbolNotFoundError": ("SYMBOL_NOT_FOUND", False),
    "RateLimitError": ("RATE_LIMIT_EXCEEDED", True),
    "ProviderUnavailableError": ("PROVIDER_UNAVAILABLE", True),
    "AuthenticationError": ("INVALID_API_KEY", False),
    "AuthorizationError": ("FORBIDDEN_PLAN_LIMIT", False),
    "DataValidationError": ("INVALID_TARGET_DATA", False),
}


def _item_error(
    error: dict[str, Any], codes: dict[str, tuple[str, bool]] | None = None
) -> Exception:
    """Rebuild one per-symbol error from a nested SDK batch result."""
    code = error.get("code", "PROVIDER_ERROR")
    retryable = bool(error.get("retryable", False))
    if codes is not None:
        code, retryable = codes.get(code, ("PROVIDER_ERROR", False))
    return MarketDataError(
        error.get("message", "Market data unavailable."), code, retryable=retryable
    )


def _single(result: dict[str, Any], key: str, symbol: str) -> dict[str, Any]:
    rows = result.get(key)
    if (
        not isinstance(rows, list)
        or len(rows) != 1
        or not isinstance(rows[0], dict)
        or rows[0].get("symbol") != symbol
    ):
        raise calculation_error(f"Missing {key} data.", "INVALID_PRICE_DATA")
    return rows[0]


def _decimal(value: Any, label: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, Decimal | int | float | str):
        raise calculation_error(f"Invalid {label}.", "INVALID_PRICE_DATA")
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise calculation_error(f"Invalid {label}.", "INVALID_PRICE_DATA") from None
    if not number.is_finite() or number <= 0:
        raise calculation_error(f"Invalid {label}.", "INVALID_PRICE_DATA")
    return number


class CalculationService:
    """Calculate support-minus-ATR stops; each symbol succeeds atomically."""

    def __init__(
        self,
        company_service: CompanyPricing,
        settings: StopLossSettings | None = None,
        *,
        today: Callable[[], date] = date.today,
        cache: ResponseCache | None = None,
        analyst_service: AnalystTargets | None = None,
    ) -> None:
        self.company_service = company_service
        self.analyst_service = analyst_service
        self.settings = settings if settings is not None else StopLossSettings()
        self._today = today
        self._cache = cache
        # Settings change the result, so they are part of the cache key.
        digest = hashlib.sha256(self.settings.model_dump_json().encode())
        self._settings_tag = digest.hexdigest()[:8]

    async def _get_current_price(self, symbol: str) -> float:
        """Isolated temporary source, to be replaced by get_current_price later."""
        result = await self.company_service.get_summary([symbol])
        if result.get("errors"):
            error = result["errors"][0]
            raise MarketDataError(error["message"], error["code"], retryable=error["retryable"])
        companies = result.get("companies")
        if not isinstance(companies, list) or len(companies) != 1:
            raise calculation_error("Missing current price.", "INVALID_PRICE_DATA")
        company = companies[0]
        price = company.get("price") if isinstance(company, dict) else None
        if (
            not isinstance(company, dict)
            or company.get("symbol") != symbol
            or isinstance(price, bool)
            or not isinstance(price, (int, float))
            or not isfinite(price)
            or price <= 0
        ):
            raise calculation_error("Invalid current price.", "INVALID_PRICE_DATA")
        return float(price)

    @staticmethod
    def _parse_horizons(horizons: list[str]) -> list[InvestmentHorizon]:
        if not isinstance(horizons, list) or not horizons:
            raise calculation_error("Provide a non-empty horizons list.", "BAD_REQUEST")
        selected: list[InvestmentHorizon] = []
        for value in horizons:
            try:
                horizon = InvestmentHorizon(value.strip().upper())
            except (AttributeError, ValueError):
                raise calculation_error(
                    "Horizons must be SHORT, MEDIUM or LONG.", "BAD_REQUEST"
                ) from None
            if horizon not in selected:
                selected.append(horizon)
        return selected

    async def get_stop_loss(
        self,
        symbols: list[str],
        horizons: list[str],
    ) -> dict[str, Any]:
        """Return companies, per-symbol errors and summary for up to 10 symbols.

        Horizons are case-insensitive and deduplicated in request order. One
        history fetch per symbol covers the longest requested calendar lookback.
        Calculations retain full precision. Response floats are rounded to two
        decimal places, except support strength, which uses three.
        """
        requested = normalize_symbols(symbols)
        selected = self._parse_horizons(horizons)
        as_of = self._today()
        periods = {
            InvestmentHorizon.SHORT: "6M",
            InvestmentHorizon.MEDIUM: "12M",
            InvestmentHorizon.LONG: "3Y",
        }
        starts = {
            h: date.fromisoformat(
                CompanyService.convert_period_code_to_from_date(periods[h], as_of_date=as_of)
            )
            for h in selected
        }
        start = min(starts.values())

        async def calculate(symbol: str) -> dict[str, Any]:
            current = await self._get_current_price(symbol)
            history = await self.company_service.get_historical_pricing(
                symbol,
                from_date=start.isoformat(),
                to_date=as_of.isoformat(),
            )
            bars = parse_bars(history.get("priceData"), as_of)
            results: dict[InvestmentHorizon, HorizonStopLoss] = {}
            for horizon in selected:
                horizon_bars = [bar for bar in bars if bar.date >= starts[horizon]]
                weekly = horizon == InvestmentHorizon.LONG
                if weekly:
                    horizon_bars = weekly_bars(horizon_bars, as_of)
                prefix = horizon.value.lower()
                period: int = getattr(self.settings, f"{prefix}_atr_period")
                buffer: float = getattr(self.settings, f"{prefix}_atr_buffer")
                window: int = getattr(self.settings, f"{prefix}_swing_window")
                if len(horizon_bars) < max(period + 1, 2 * window + 1):
                    raise calculation_error(
                        f"Insufficient history for {horizon.value}.", "INSUFFICIENT_HISTORY"
                    )
                atr = calculate_atr(horizon_bars, period)
                zone = select_support(
                    horizon_bars,
                    find_swing_lows(horizon_bars, window),
                    atr,
                    current,
                    buffer,
                    window,
                )
                stop = zone.price - atr * buffer
                results[horizon] = HorizonStopLoss(
                    stop_loss=StopLoss(price=stop, downside_pct=(current - stop) / current * 100),
                    support=Support(price=zone.price, strength=zone.strength, touches=zone.touches),
                    volatility=Volatility(
                        atr=atr,
                        atr_period=period,
                        atr_timeframe="WEEKLY" if weekly else "DAILY",
                        buffer_multiplier=buffer,
                    ),
                )
            result = CompanyStopLoss(
                symbol=symbol, current_price=current, horizons=results
            ).model_dump(mode="json")
            result["currentPrice"] = round(result["currentPrice"], 2)
            for outcome in result["horizons"].values():
                for section_name in ("stopLoss", "support", "volatility"):
                    section = outcome[section_name]
                    for key, value in section.items():
                        if isinstance(value, float):
                            digits = 3 if section_name == "support" and key == "strength" else 2
                            section[key] = round(value, digits)
            return result

        horizon_tag = ",".join(sorted(h.value for h in selected))

        def key_for(symbol: str) -> str:
            return make_key("stop_loss", "v1", symbol, horizon_tag, self._settings_tag)

        result = await run_cached(
            self._cache,
            POLICIES["CalculationService.get_stop_loss"],
            requested,
            key_for,
            calculate,
            lambda fetch: collect_batch(requested, fetch, "companies"),
        )
        # Cached entries are keyed by sorted horizons; restore request order.
        for company in result["companies"]:
            company["horizons"] = {h.value: company["horizons"][h.value] for h in selected}
        return result

    async def get_risk_reward(
        self,
        symbols: list[str],
        horizons: list[str],
    ) -> dict[str, Any]:
        """Return long-position risk-reward per symbol and horizon for up to 10 symbols.

        Inputs per symbol: current price (CompanyService.get_price_quote), the
        median analyst target (AnalystService.get_targets) and the stop-loss price
        per horizon (get_stop_loss). risk = price - stop, reward = target - price,
        risk_reward_ratio = reward / risk. Values are Decimals rounded to two
        places; risk_level ranks the unrounded ratio. Any failed input fails that
        symbol only.
        """
        requested = normalize_symbols(symbols)
        selected = self._parse_horizons(horizons)
        if self.analyst_service is None:
            raise MarketDataError(
                "Risk-reward needs an analyst service.", "CONFIGURATION_ERROR", retryable=False
            )
        analyst = self.analyst_service
        horizon_names = [h.value for h in selected]

        async def price_of(symbol: str) -> Decimal:
            result = await self.company_service.get_price_quote([symbol])
            if result.get("errors"):
                raise _item_error(result["errors"][0])
            return _decimal(_single(result, "quotes", symbol).get("price"), "current price")

        async def target_of(symbol: str) -> Decimal:
            result = await analyst.get_targets([symbol])
            if result.get("errors"):
                raise _item_error(result["errors"][0], _ANALYST_ERROR_CODES)
            return _decimal(_single(result, "priceTargets", symbol).get("median"), "median target")

        async def stops_of(symbol: str) -> dict[InvestmentHorizon, Decimal]:
            result = await self.get_stop_loss([symbol], horizon_names)
            if result.get("errors"):
                raise _item_error(result["errors"][0])
            company = _single(result, "companies", symbol)
            try:
                return {
                    h: _decimal(company["horizons"][h.value]["stopLoss"]["price"], "stop loss")
                    for h in selected
                }
            except (KeyError, TypeError):
                raise calculation_error("Missing stop-loss data.", "INVALID_PRICE_DATA") from None

        async def calculate(symbol: str) -> dict[str, Any]:
            outcomes = await asyncio.gather(
                price_of(symbol), target_of(symbol), stops_of(symbol), return_exceptions=True
            )
            for outcome in outcomes:
                if isinstance(outcome, BaseException):
                    raise outcome
            price, target, stops = outcomes
            assert isinstance(price, Decimal) and isinstance(target, Decimal)
            assert isinstance(stops, dict)
            return CompanyRiskReward(
                symbol=symbol,
                current_price=price.quantize(Decimal("0.01")),
                target_price=target.quantize(Decimal("0.01")),
                horizons={h: calculate_risk_reward(price, target, stops[h]) for h in selected},
            ).model_dump(mode="json")

        horizon_tag = ",".join(sorted(horizon_names))

        def key_for(symbol: str) -> str:
            return make_key("risk_reward", "v1", symbol, horizon_tag, self._settings_tag)

        result = await run_cached(
            self._cache,
            POLICIES["CalculationService.get_risk_reward"],
            requested,
            key_for,
            calculate,
            lambda fetch: collect_batch(requested, fetch, "companies"),
        )
        # Fresh and cached rows are JSON-ready; restore Decimals and request order.
        companies = []
        for row in result["companies"]:
            company = CompanyRiskReward.model_validate(row).model_dump()
            company["horizons"] = {h.value: company["horizons"][h] for h in selected}
            companies.append(company)
        result["companies"] = companies
        return result
