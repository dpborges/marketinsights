"""Technical endpoints: insights from price history and comparative performance.

GET /api/v1/technical/relative-strength?symbols=NVDA,MSFT&benchmark=SPY&periods=1M,3M
compares each stock's return with the benchmark's over the same sessions.
GET /api/v1/technical/volume-analysis?symbols=NVDA&periods=1W,2W&baselineDays=50&view=llm
checks whether volume confirms each recent price move (standard or LLM view).
GET /api/v1/technical/rsi?symbols=NVDA,AUR&periodLength=14&view=llm
returns Wilder RSI from completed daily sessions with zone, momentum and trend.
Item failures return HTTP 200 in errors; invalid queries return 400;
operation-wide outages/timeouts return 503/504.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from mi_api.dependencies.company import get_company_symbols
from mi_api.dependencies.technical import (
    get_baseline_days,
    get_period_length,
    get_rsi_service,
    get_rsi_timeframe,
    get_technical_benchmark,
    get_technical_periods,
    get_technical_service,
    get_volume_periods,
    get_volume_service,
)
from mi_api.dependencies.views import get_response_view
from mi_api.schemas.company import CompanyOperationErrorResponse
from mi_api.schemas.errors import ErrorEnvelope
from mi_api.schemas.technical import (
    RelativeStrengthLlmResponse,
    RelativeStrengthResponse,
    RsiLlmResponse,
    RsiResponse,
    VolumeAnalysisLlmResponse,
    VolumeAnalysisStandardResponse,
)
from mi_sdk.domain.response_view import ResponseView
from mi_sdk.services.technical_service import TechnicalService
from mi_sdk.views import relative_strength as relative_strength_view
from mi_sdk.views import rsi as rsi_view
from mi_sdk.views.volume_analysis import to_llm, to_standard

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
    response_model=RelativeStrengthResponse | RelativeStrengthLlmResponse,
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
    view: Annotated[ResponseView, Depends(get_response_view)] = ResponseView.STANDARD,
) -> RelativeStrengthResponse | RelativeStrengthLlmResponse:
    """Return excess return and RS ratio per symbol and period, retaining item errors."""
    result = await service.get_relative_strength(symbols, benchmark=benchmark, periods=periods)
    standard = RelativeStrengthResponse.model_validate(result)
    if view is ResponseView.LLM:
        return RelativeStrengthLlmResponse.model_validate(
            relative_strength_view.to_llm(standard.model_dump(mode="json", by_alias=True))
        )
    return standard


@router.get(
    "/volume-analysis",
    response_model=VolumeAnalysisStandardResponse | VolumeAnalysisLlmResponse,
    summary="Get volume analysis (standard or LLM view)",
    description=(
        "For each symbol and period, compare the period's average daily volume with the "
        "baselineDays sessions immediately before it (relativeVolume, above-average days), "
        "add On-Balance Volume and price trends, and combine them into a volume signal such as "
        "BULLISH_CONFIRMATION or BEARISH_DIVERGENCE. view=standard returns every number; "
        "view=llm returns an analysis-first record per period (signal, one-line "
        "interpretation, ratios and trends, no raw share counts) plus a definitions block "
        "explaining each metric and threshold once."
    ),
)
async def volume_analysis(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    periods: Annotated[list[str], Depends(get_volume_periods)],
    baseline_days: Annotated[int, Depends(get_baseline_days)],
    view: Annotated[ResponseView, Depends(get_response_view)],
    service: Annotated[TechnicalService, Depends(get_volume_service)],
) -> VolumeAnalysisStandardResponse | VolumeAnalysisLlmResponse:
    """Run the analysis once, then map it to the requested view."""
    result = await service.get_volume_analysis(
        symbols, periods=periods, baseline_days=baseline_days
    )
    if view is ResponseView.LLM:
        return VolumeAnalysisLlmResponse.model_validate(to_llm(result))
    return VolumeAnalysisStandardResponse.model_validate(to_standard(result))


@router.get(
    "/rsi",
    response_model=RsiResponse | RsiLlmResponse,
    summary="Get the Relative Strength Index (standard or LLM view)",
    description=(
        "Wilder RSI per symbol from dividend-adjusted daily closes of completed sessions "
        "(today's bar counts after 16:15 ET), with the previous session's RSI, trend "
        "(RISING / FALLING / FLAT, ±1 point), zone (OVERSOLD < 30, STRONG_BEARISH 30–40, "
        "MODERATE_BEARISH 40–50, MODERATE_BULLISH 50–60, STRONG_BULLISH 60–70, "
        "OVERBOUGHT > 70), momentum and the last 10 sessions. view=llm returns an "
        "analysis-first record per stock with an interpretation and definitions."
    ),
)
async def rsi(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    period_length: Annotated[int, Depends(get_period_length)],
    timeframe: Annotated[str, Depends(get_rsi_timeframe)],
    service: Annotated[TechnicalService, Depends(get_rsi_service)],
    view: Annotated[ResponseView, Depends(get_response_view)] = ResponseView.STANDARD,
) -> RsiResponse | RsiLlmResponse:
    """Compute RSI once, then map it to the requested view."""
    standard = RsiResponse.model_validate(
        await service.get_rsi(symbols, period_length=period_length, timeframe=timeframe)
    )
    if view is ResponseView.LLM:
        return RsiLlmResponse.model_validate(
            rsi_view.to_llm(standard.model_dump(mode="json", by_alias=True))
        )
    return standard
