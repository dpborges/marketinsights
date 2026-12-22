"""Calculation API for up to ten unique comma-separated stock symbols.

GET /api/v1/calculation/stop-loss?symbols=META&horizons=SHORT,MEDIUM
returns the SDK's companies, errors, and summary unchanged.
GET /api/v1/calculation/risk-reward?symbols=AAPL&horizons=SHORT returns, per
horizon, the long-position risk, reward, risk_reward_ratio (reward / risk) and
risk_level from the current price, median analyst target and stop-loss price.
Both routes share the symbols and horizons rules below. Horizons are
case-insensitive and default to SHORT when omitted. Empty symbol entries are
ignored. Invalid queries return 400; item failures return 200; operation-wide
outages/timeouts use the central SDK exception handler (503/504).
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from mi_api.dependencies.calculation import (
    get_calculation_horizons,
    get_calculation_service,
    get_calculation_symbols,
)
from mi_api.dependencies.views import get_response_view
from mi_api.schemas.calculation import (
    RiskRewardLlmResponse,
    RiskRewardResponse,
    StopLossLlmResponse,
    StopLossResponse,
)
from mi_api.schemas.company import CompanyOperationErrorResponse
from mi_api.schemas.errors import ErrorEnvelope
from mi_sdk.domain.response_view import ResponseView
from mi_sdk.services.calculation_service import CalculationService
from mi_sdk.views import calculation as calculation_view

router = APIRouter(
    prefix="/calculation",
    tags=["calculation"],
    responses={
        400: {"model": ErrorEnvelope, "description": "Invalid symbols or horizons query"},
        503: {"model": CompanyOperationErrorResponse, "description": "Market data unavailable"},
        504: {
            "model": CompanyOperationErrorResponse,
            "description": "Market data request timed out",
        },
    },
)


@router.get(
    "/stop-loss",
    response_model=StopLossResponse | StopLossLlmResponse,
    summary="Calculate stop-loss prices",
)
async def stop_loss(
    symbols: Annotated[list[str], Depends(get_calculation_symbols)],
    horizons: Annotated[list[str], Depends(get_calculation_horizons)],
    service: Annotated[CalculationService, Depends(get_calculation_service)],
    view: Annotated[ResponseView, Depends(get_response_view)] = ResponseView.STANDARD,
) -> StopLossResponse | StopLossLlmResponse:
    """Return stop-loss calculations for each requested symbol and investment horizon."""
    standard = StopLossResponse.model_validate(await service.get_stop_loss(symbols, horizons))
    if view is ResponseView.LLM:
        return StopLossLlmResponse.model_validate(
            calculation_view.to_llm_stop_loss(standard.model_dump(mode="json", by_alias=True))
        )
    return standard


@router.get(
    "/risk-reward",
    response_model=RiskRewardResponse | RiskRewardLlmResponse,
    summary="Calculate risk-reward ratios",
)
async def risk_reward(
    symbols: Annotated[list[str], Depends(get_calculation_symbols)],
    horizons: Annotated[list[str], Depends(get_calculation_horizons)],
    service: Annotated[CalculationService, Depends(get_calculation_service)],
    view: Annotated[ResponseView, Depends(get_response_view)] = ResponseView.STANDARD,
) -> RiskRewardResponse | RiskRewardLlmResponse:
    """Return risk-reward and risk level for each requested symbol and investment horizon."""
    standard = RiskRewardResponse.model_validate(await service.get_risk_reward(symbols, horizons))
    if view is ResponseView.LLM:
        return RiskRewardLlmResponse.model_validate(
            calculation_view.to_llm_risk_reward(standard.model_dump(mode="json", by_alias=True))
        )
    return standard
