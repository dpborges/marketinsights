"""Company endpoints accepting up to ten unique comma-separated symbols.

GET /api/v1/company/profile?symbols=META,MSFT returns full company profiles.
GET /api/v1/company/summary?symbols=META returns selected company fields.
GET /api/v1/company/price-quote?symbols=AAPL returns price, change, and volume.
Profile and summary return SDK companies; price-quote returns quotes. All include
errors and summary. Item failures return HTTP 200;
invalid queries return 400; operation-wide outages/timeouts return 503/504.
"""

from typing import Annotated

from fastapi import APIRouter, Depends

from mi_api.dependencies.company import get_company_service, get_company_symbols
from mi_api.dependencies.views import get_response_view
from mi_api.schemas.company import (
    CompanyOperationErrorResponse,
    CompanyPriceQuoteLlmResponse,
    CompanyPriceQuoteResponse,
    CompanyProfileLlmResponse,
    CompanyProfileResponse,
    CompanySummaryLlmResponse,
    CompanySummaryResponse,
)
from mi_api.schemas.errors import ErrorEnvelope
from mi_sdk.domain.response_view import ResponseView
from mi_sdk.services.company_service import CompanyService
from mi_sdk.views import company as company_view

router = APIRouter(
    prefix="/company",
    tags=["company"],
    responses={
        400: {"model": ErrorEnvelope, "description": "Invalid symbols query"},
        503: {"model": CompanyOperationErrorResponse, "description": "Market data unavailable"},
        504: {
            "model": CompanyOperationErrorResponse,
            "description": "Market data request timed out",
        },
    },
)


@router.get(
    "/profile",
    response_model=CompanyProfileResponse | CompanyProfileLlmResponse,
    summary="Get company profiles",
)
async def company_profile(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    service: Annotated[CompanyService, Depends(get_company_service)],
    view: Annotated[ResponseView, Depends(get_response_view)] = ResponseView.STANDARD,
) -> CompanyProfileResponse | CompanyProfileLlmResponse:
    """Return full SDK profiles, retaining all provider-supplied profile fields."""
    standard = CompanyProfileResponse.model_validate(await service.get_profile(symbols))
    if view is ResponseView.LLM:
        return CompanyProfileLlmResponse.model_validate(
            company_view.to_llm_profile(standard.model_dump(mode="json", by_alias=True))
        )
    return standard


@router.get(
    "/summary",
    response_model=CompanySummaryResponse | CompanySummaryLlmResponse,
    summary="Get company summaries",
)
async def company_summary(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    service: Annotated[CompanyService, Depends(get_company_service)],
    view: Annotated[ResponseView, Depends(get_response_view)] = ResponseView.STANDARD,
) -> CompanySummaryResponse | CompanySummaryLlmResponse:
    """Return symbol, name, price, sector, and industry with batch diagnostics."""
    standard = CompanySummaryResponse.model_validate(await service.get_summary(symbols))
    if view is ResponseView.LLM:
        return CompanySummaryLlmResponse.model_validate(
            company_view.to_llm_summary(standard.model_dump(mode="json", by_alias=True))
        )
    return standard


@router.get(
    "/price-quote",
    response_model=CompanyPriceQuoteResponse | CompanyPriceQuoteLlmResponse,
    summary="Get short price quotes",
)
async def company_price_quote(
    symbols: Annotated[list[str], Depends(get_company_symbols)],
    service: Annotated[CompanyService, Depends(get_company_service)],
    view: Annotated[ResponseView, Depends(get_response_view)] = ResponseView.STANDARD,
) -> CompanyPriceQuoteResponse | CompanyPriceQuoteLlmResponse:
    """Return symbol, price, change, and volume with batch diagnostics."""
    standard = CompanyPriceQuoteResponse.model_validate(await service.get_price_quote(symbols))
    if view is ResponseView.LLM:
        return CompanyPriceQuoteLlmResponse.model_validate(
            company_view.to_llm_price_quote(standard.model_dump(mode="json", by_alias=True))
        )
    return standard
