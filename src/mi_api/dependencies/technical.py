"""Technical query validation and configured SDK dependency."""

from typing import Annotated

from fastapi import Depends, Query

from mi_api.dependencies.cache import get_response_cache
from mi_api.dependencies.company import get_company_symbols
from mi_api.errors import APIError
from mi_sdk.cache import ResponseCache
from mi_sdk.config.settings import SDKSettings
from mi_sdk.factory import ServiceFactory
from mi_sdk.services.technical_service import (
    DEFAULT_BENCHMARK,
    DEFAULT_PERIODS,
    TECHNICAL_PERIODS,
    TechnicalService,
)

ALLOWED_PERIODS = list(TECHNICAL_PERIODS)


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
    if periods is None:
        return list(DEFAULT_PERIODS)
    items = [value.strip().upper() for value in periods.split(",")]
    if not any(items) or any(value not in TECHNICAL_PERIODS for value in items):
        raise APIError(
            "INVALID_QUERY_PARAMETER",
            "Invalid period value provided",
            400,
            parameter="periods",
            allowed_values=ALLOWED_PERIODS,
        )
    return list(dict.fromkeys(items))


def get_technical_service(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    benchmark: Annotated[str, Depends(get_technical_benchmark)],
    periods: Annotated[list[str], Depends(get_technical_periods)],
    cache: Annotated[ResponseCache | None, Depends(get_response_cache)],
) -> TechnicalService:
    """Construct the service only after query validation succeeds."""
    return ServiceFactory(SDKSettings(), response_cache=cache).create_technical_service()
