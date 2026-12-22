"""Analyst API endpoints accepting one to ten comma-separated symbols.

GET /api/v1/analyst/consensus?symbols=NVDA returns ratings and recommendations.
GET /api/v1/analyst/targets?symbols=AAPL,META returns flat price-target records.
Per-symbol SDK errors remain in the response's errors list with HTTP 200.
Missing symbols and requests exceeding ten symbols return HTTP 400.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from mi_api.dependencies.analyst import get_analyst_service, get_analyst_symbols
from mi_api.dependencies.views import get_response_view
from mi_api.schemas.analyst import (
    AnalystConsensusLlmResponse,
    AnalystConsensusResponse,
    AnalystTargetsLlmResponse,
    AnalystTargetsResponse,
)
from mi_api.schemas.errors import ErrorEnvelope
from mi_sdk.domain.response_view import ResponseView
from mi_sdk.services.analyst_service import AnalystService
from mi_sdk.views import analyst as analyst_view

router = APIRouter(
    prefix="/analyst",
    tags=["analyst"],
    responses={
        400: {"model": ErrorEnvelope, "description": "Invalid symbols query"},
        503: {"model": ErrorEnvelope, "description": "Required service unavailable"},
    },
)


@router.get(
    "/consensus",
    response_model=AnalystConsensusResponse | AnalystConsensusLlmResponse,
    summary="Get analyst consensus",
)
async def analyst_consensus(
    symbols: Annotated[list[str], Depends(get_analyst_symbols)],
    service: Annotated[AnalystService, Depends(get_analyst_service)],
    view: Annotated[ResponseView, Depends(get_response_view)] = ResponseView.STANDARD,
) -> AnalystConsensusResponse | AnalystConsensusLlmResponse:
    """Return analyst counts and overall recommendations, retaining per-symbol errors."""
    standard = AnalystConsensusResponse.model_validate(await service.get_consensus(symbols))
    if view is ResponseView.LLM:
        return AnalystConsensusLlmResponse.model_validate(
            analyst_view.to_llm_consensus(standard.model_dump(mode="json", by_alias=True))
        )
    return standard


@router.get(
    "/targets",
    response_model=AnalystTargetsResponse | AnalystTargetsLlmResponse,
    summary="Get analyst price targets",
)
async def analyst_targets(
    symbols: Annotated[list[str], Depends(get_analyst_symbols)],
    service: Annotated[AnalystService, Depends(get_analyst_service)],
    view: Annotated[ResponseView, Depends(get_response_view)] = ResponseView.STANDARD,
) -> AnalystTargetsResponse | AnalystTargetsLlmResponse:
    """Return high, low, median, and consensus targets, retaining per-symbol errors."""
    standard = AnalystTargetsResponse.model_validate(await service.get_targets(symbols))
    if view is ResponseView.LLM:
        return AnalystTargetsLlmResponse.model_validate(
            analyst_view.to_llm_targets(standard.model_dump(mode="json", by_alias=True))
        )
    return standard
