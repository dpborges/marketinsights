"""Earnings growth endpoints for up to ten unique comma-separated symbols.

GET /api/v1/earnings/quarterly?symbols=IBM,ORCL&limit=4&fields=headline returns,
per symbol, the latest `limit` quarters (default 4) of income-statement growth:
anchor fields plus the requested field groups, as Decimal ratio strings.
GET /api/v1/earnings/yoy-growth-score?symbols=IBM,ORCL&limit=8 returns, per
symbol, the YoY growth score band, its 1-10 value and the revenue trend, scored
on exactly `limit` quarters (8 to 40, default 8).
GET /api/v1/earnings/actual-vs-estimates?symbols=NVDA,IBM&limit=2 returns, per
symbol, the last `limit` reported quarters (default 4, 1 to 40) of actual vs.
estimated EPS and revenue with diffs, surprises and beat/miss statuses.
GET /api/v1/earnings/surprise-summary?symbols=NVDA,IBM&limit=12 returns, per
symbol, the latest and average EPS/revenue surprise % (2 places) and the
consecutive EPS/revenue beat streaks over the last `limit` reported quarters
(default 12, 1 to 20).
GET /api/v1/earnings/field-groups lists the anchor fields and every field group.
Item failures return HTTP 200; invalid queries return 400; operation-wide
outages/timeouts return 503/504.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from mi_api.dependencies.company import get_company_symbols
from mi_api.dependencies.earnings import (
    EstimatesLimitQuery,
    FieldsQuery,
    QuarterlyLimitQuery,
    ScoreLimitQuery,
    SummaryLimitQuery,
    get_earnings_service,
    parse_fields,
    parse_limit,
)
from mi_api.schemas.company import CompanyOperationErrorResponse
from mi_api.schemas.earnings import (
    EarningsEstimatesResponse,
    EarningsFieldGroupsResponse,
    EarningsSurpriseSummaryResponse,
    QuarterlyEarningsResponse,
    YoyGrowthScoreResponse,
)
from mi_api.schemas.errors import ErrorEnvelope
from mi_sdk.services.earnings_service import (
    DEFAULT_ESTIMATE_LIMIT,
    DEFAULT_SUMMARY_LIMIT,
    MAX_SUMMARY_LIMIT,
    MIN_SCORE_LIMIT,
    EarningsService,
)

router = APIRouter(
    prefix="/earnings",
    tags=["earnings"],
    responses={
        400: {"model": ErrorEnvelope, "description": "Invalid query parameter"},
        503: {"model": CompanyOperationErrorResponse, "description": "Market data unavailable"},
        504: {
            "model": CompanyOperationErrorResponse,
            "description": "Market data request timed out",
        },
    },
)


@router.get(
    "/quarterly",
    response_model=QuarterlyEarningsResponse,
    summary="Get quarterly income-statement growth by field group",
)
async def quarterly_earnings(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    service: Annotated[EarningsService, Depends(get_earnings_service)],
    limit: QuarterlyLimitQuery = "4",
    fields: FieldsQuery = "headline",
) -> QuarterlyEarningsResponse:
    """Return anchor fields plus the requested growth field groups per quarter."""
    result = await service.get_quarterly_earnings_growth(
        symbols, period="quarter", limit=parse_limit(limit), fields=parse_fields(fields)
    )
    return QuarterlyEarningsResponse.model_validate(result)


@router.get(
    "/yoy-growth-score",
    response_model=YoyGrowthScoreResponse,
    summary="Get the year-over-year growth score",
)
async def yoy_growth_score(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    service: Annotated[EarningsService, Depends(get_earnings_service)],
    limit: ScoreLimitQuery = str(MIN_SCORE_LIMIT),
) -> YoyGrowthScoreResponse:
    """Return the growth score band, value and revenue trend per symbol."""
    result = await service.get_yoy_growth_score(
        symbols,
        limit=parse_limit(limit, minimum=MIN_SCORE_LIMIT),
    )
    return YoyGrowthScoreResponse.model_validate(result)


@router.get(
    "/actual-vs-estimates",
    response_model=EarningsEstimatesResponse,
    summary="Get actual vs. estimated EPS and revenue for recent quarters",
)
async def actual_vs_estimates(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    service: Annotated[EarningsService, Depends(get_earnings_service)],
    limit: EstimatesLimitQuery = str(DEFAULT_ESTIMATE_LIMIT),
) -> EarningsEstimatesResponse:
    """Return the last `limit` reported quarters' actuals vs. estimates per symbol."""
    result = await service.get_actual_vs_estimates(
        symbols, period="quarter", limit=parse_limit(limit)
    )
    return EarningsEstimatesResponse.model_validate(result)


@router.get(
    "/surprise-summary",
    response_model=EarningsSurpriseSummaryResponse,
    summary="Get EPS and revenue surprise % and beat streaks",
)
async def surprise_summary(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    service: Annotated[EarningsService, Depends(get_earnings_service)],
    limit: SummaryLimitQuery = str(DEFAULT_SUMMARY_LIMIT),
) -> EarningsSurpriseSummaryResponse:
    """Return surprise percentages and consecutive beat streaks per symbol."""
    result = await service.get_surprise_summary(
        symbols, limit=parse_limit(limit, maximum=MAX_SUMMARY_LIMIT)
    )
    return EarningsSurpriseSummaryResponse.model_validate(result)


@router.get(
    "/field-groups",
    response_model=EarningsFieldGroupsResponse,
    summary="List the anchor fields and growth field groups",
)
async def field_groups() -> EarningsFieldGroupsResponse:
    """Return the values accepted by /quarterly's fields parameter and their fields."""
    return EarningsFieldGroupsResponse.model_validate(EarningsService.field_groups())
