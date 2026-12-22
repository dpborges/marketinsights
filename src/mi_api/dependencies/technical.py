"""Technical query validation and configured SDK dependency."""

from typing import Annotated

from fastapi import Depends, Query

from mi_api.dependencies.cache import get_response_cache
from mi_api.dependencies.company import get_company_symbols
from mi_api.dependencies.views import get_response_view  # noqa: F401 (re-exported)
from mi_api.errors import APIError
from mi_sdk.cache import ResponseCache
from mi_sdk.config.settings import SDKSettings
from mi_sdk.factory import ServiceFactory
from mi_sdk.services.exceptions import MarketDataError
from mi_sdk.services.technical_service import (
    DEFAULT_BASELINE_DAYS,
    DEFAULT_BENCHMARK,
    DEFAULT_PERIODS,
    DEFAULT_RSI_PERIOD,
    DEFAULT_VOLUME_PERIODS,
    MAX_BASELINE_DAYS,
    MAX_RSI_PERIOD,
    MIN_BASELINE_DAYS,
    MIN_RSI_PERIOD,
    RSI_TIMEFRAMES,
    TECHNICAL_PERIODS,
    VOLUME_PERIODS,
    TechnicalService,
    normalize_timeframe,
)

ALLOWED_PERIODS = list(TECHNICAL_PERIODS)
ALLOWED_VOLUME_PERIODS = list(VOLUME_PERIODS)


def get_technical_benchmark(
    benchmark: Annotated[
        str,
        Query(description="One benchmark symbol; defaults to SPY.", examples=["SPY", "QQQ"]),
    ] = DEFAULT_BENCHMARK,
) -> str:
    value = benchmark.strip().upper()
    if not value or "," in value or any(char.isspace() for char in value):
        raise APIError(
            "INVALID_QUERY_PARAMETER",
            "Provide one benchmark symbol",
            400,
            parameter="benchmark",
        )
    return value


def get_technical_periods(
    periods: Annotated[
        str | None,
        Query(
            description=(
                f"Comma-separated period codes: {', '.join(ALLOWED_PERIODS)} "
                f"(case-insensitive); defaults to {','.join(DEFAULT_PERIODS)}."
            ),
            examples=["2W,1M,3M,6M,1Y"],
        ),
    ] = None,
) -> list[str]:
    return _parse_period_list(periods, ALLOWED_PERIODS, DEFAULT_PERIODS)


def _parse_period_list(
    value: str | None, allowed: list[str], default: tuple[str, ...]
) -> list[str]:
    if value is None:
        return list(default)
    items = [item.strip().upper() for item in value.split(",")]
    if not any(items) or any(item not in allowed for item in items):
        raise APIError(
            "INVALID_QUERY_PARAMETER",
            "Invalid period value provided",
            400,
            parameter="periods",
            allowed_values=allowed,
        )
    return list(dict.fromkeys(items))


def get_volume_periods(
    periods: Annotated[
        str | None,
        Query(
            description=(
                f"Comma-separated period codes: {', '.join(ALLOWED_VOLUME_PERIODS)} "
                f"(case-insensitive); defaults to {','.join(DEFAULT_VOLUME_PERIODS)}."
            ),
            examples=["1W,2W,1M,3M"],
        ),
    ] = None,
) -> list[str]:
    return _parse_period_list(periods, ALLOWED_VOLUME_PERIODS, DEFAULT_VOLUME_PERIODS)


def get_baseline_days(
    baseline_days: Annotated[
        str,
        Query(
            alias="baselineDays",
            description=(
                "Sessions immediately before each period used as the normal-volume baseline, "
                f"{MIN_BASELINE_DAYS} to {MAX_BASELINE_DAYS}; defaults to {DEFAULT_BASELINE_DAYS}."
            ),
            examples=["50"],
        ),
    ] = str(DEFAULT_BASELINE_DAYS),
) -> int:
    text = baseline_days.strip()
    if not text.isdigit() or not MIN_BASELINE_DAYS <= int(text) <= MAX_BASELINE_DAYS:
        raise APIError(
            "INVALID_QUERY_PARAMETER",
            f"baselineDays must be an integer from {MIN_BASELINE_DAYS} to {MAX_BASELINE_DAYS}",
            400,
            parameter="baselineDays",
        )
    return int(text)


def get_period_length(
    period_length: Annotated[
        str,
        Query(
            alias="periodLength",
            description=(
                f"RSI period in daily sessions, {MIN_RSI_PERIOD} to {MAX_RSI_PERIOD}; "
                f"defaults to {DEFAULT_RSI_PERIOD}."
            ),
            examples=["14"],
        ),
    ] = str(DEFAULT_RSI_PERIOD),
) -> int:
    text = period_length.strip()
    if not text.isdigit() or not MIN_RSI_PERIOD <= int(text) <= MAX_RSI_PERIOD:
        raise APIError(
            "INVALID_QUERY_PARAMETER",
            f"periodLength must be an integer from {MIN_RSI_PERIOD} to {MAX_RSI_PERIOD}",
            400,
            parameter="periodLength",
        )
    return int(text)


def get_rsi_timeframe(
    timeframe: Annotated[
        str,
        Query(description="Candle timeframe; daily only: 1day (also 1d or 1)."),
    ] = "1day",
) -> str:
    try:
        return normalize_timeframe(timeframe)
    except MarketDataError:
        raise APIError(
            "INVALID_QUERY_PARAMETER",
            "Unsupported timeframe",
            400,
            parameter="timeframe",
            allowed_values=list(RSI_TIMEFRAMES),
        ) from None


def get_rsi_service(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    period_length: Annotated[int, Depends(get_period_length)],
    timeframe: Annotated[str, Depends(get_rsi_timeframe)],
    cache: Annotated[ResponseCache | None, Depends(get_response_cache)],
) -> TechnicalService:
    """Construct the service only after query validation succeeds."""
    return ServiceFactory(SDKSettings(), response_cache=cache).create_technical_service()


def get_volume_service(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    periods: Annotated[list[str], Depends(get_volume_periods)],
    baseline_days: Annotated[int, Depends(get_baseline_days)],
    cache: Annotated[ResponseCache | None, Depends(get_response_cache)],
) -> TechnicalService:
    """Construct the service only after query validation succeeds."""
    return ServiceFactory(SDKSettings(), response_cache=cache).create_technical_service()


def get_technical_service(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    benchmark: Annotated[str, Depends(get_technical_benchmark)],
    periods: Annotated[list[str], Depends(get_technical_periods)],
    cache: Annotated[ResponseCache | None, Depends(get_response_cache)],
) -> TechnicalService:
    """Construct the service only after query validation succeeds."""
    return ServiceFactory(SDKSettings(), response_cache=cache).create_technical_service()
