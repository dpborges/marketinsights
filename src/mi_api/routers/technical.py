"""Technical endpoints: insights from price history and comparative performance.

GET /api/v1/technical/relative-strength?symbols=NVDA,MSFT&benchmark=SPY&periods=1M,3M
compares each stock's return with the benchmark's over the same sessions.
Item failures return HTTP 200 in errors; invalid queries return 400;
operation-wide outages/timeouts return 503/504.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from mi_api.dependencies.company import get_company_symbols
from mi_api.dependencies.technical import (
    get_technical_benchmark,
    get_technical_periods,
    get_technical_service,
)
from mi_api.schemas.company import CompanyOperationErrorResponse
from mi_api.schemas.errors import ErrorEnvelope
from mi_api.schemas.technical import RelativeStrengthResponse
from mi_sdk.services.technical_service import TechnicalService

router = APIRouter(
    prefix="/technical",
    tags=["technical"],
    responses={
        400: {"model": ErrorEnvelope, "description": "Invalid symbols, benchmark or periods"},
        404: {"model": CompanyOperationErrorResponse, "description": "Benchmark not found"},
        503: {"model": CompanyOperationErrorResponse, "description": "Market data unavailable"},
        504: {
            "model": CompanyOperationErrorResponse,
            "description": "Market data request timed out",
        },
    },
)


@router.get(
    "/relative-strength",
    response_model=RelativeStrengthResponse,
    summary="Get relative strength vs a benchmark",
    description=(
        "For each symbol and period, compare the stock's dividend-adjusted return with the "
        "benchmark's over the same trading sessions. excessReturnPct = stock return % minus "
        "benchmark return % (percentage points). rsRatio = (1 + stock return) / "
        "(1 + benchmark return); above 1 means the stock outperformed. Period dates follow "
        "the benchmark's trading days; a period the stock has no history for returns "
        "status insufficient_history with null values."
    ),
)
async def relative_strength(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    benchmark: Annotated[str, Depends(get_technical_benchmark)],
    periods: Annotated[list[str], Depends(get_technical_periods)],
    service: Annotated[TechnicalService, Depends(get_technical_service)],
) -> RelativeStrengthResponse:
    """Return excess return and RS ratio per symbol and period, retaining item errors."""
    result = await service.get_relative_strength(symbols, benchmark=benchmark, periods=periods)
    return RelativeStrengthResponse.model_validate(result)
