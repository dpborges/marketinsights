"""Company response contracts preserving all SDK profile fields."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from mi_api.schemas.views import LlmEnvelope, LlmModel

Count = Annotated[int, Field(ge=0, strict=True)]


class CompanyItemError(BaseModel):
    symbol: str
    code: str
    message: str
    retryable: bool


class BatchSummary(BaseModel):
    requested: Count
    successful: Count
    failed: Count


class CompanyProfile(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    symbol: str


class CompanySummary(BaseModel):
    model_config = ConfigDict(strict=True)
    symbol: str
    name: str | None
    price: int | float | None
    sector: str | None
    industry: str | None


class CompanyPriceQuote(BaseModel):
    """Short quote; price and change are Decimals serialized as JSON strings."""

    symbol: str
    price: Decimal | None
    change: Decimal | None
    volume: int | None


class CompanyProfileResponse(BaseModel):
    companies: list[CompanyProfile]
    errors: list[CompanyItemError]
    summary: BatchSummary


class CompanySummaryResponse(BaseModel):
    companies: list[CompanySummary]
    errors: list[CompanyItemError]
    summary: BatchSummary


class CompanyPriceQuoteResponse(BaseModel):
    quotes: list[CompanyPriceQuote]
    errors: list[CompanyItemError]
    summary: BatchSummary


class CompanyOperationError(BaseModel):
    code: str
    message: str
    retryable: bool


class CompanyOperationErrorResponse(BaseModel):
    error: CompanyOperationError


# ---------- view=llm ----------
class CompanyProfileLlm(LlmModel):
    symbol: str
    company_name: str | None
    sector: str | None
    industry: str | None
    business_summary: str | None
    interpretation: str
    price: float | None
    currency: str | None
    market_cap: float | None
    beta: float | None
    range_low: float | None
    range_high: float | None
    range_position_pct: float | None
    change_pct: float | None
    volume: float | None
    average_volume: float | None
    relative_volume: float | None
    last_dividend: float | None
    dividend_yield_pct: float | None
    exchange: str | None
    country: str | None
    ceo: str | None
    full_time_employees: int | None
    ipo_date: str | None
    is_etf: bool | None


class CompanyProfileLlmResponse(LlmEnvelope):
    companies: list[CompanyProfileLlm]


class CompanySummaryLlm(LlmModel):
    symbol: str
    name: str | None
    sector: str | None
    industry: str | None
    price: float | None
    interpretation: str


class CompanySummaryLlmResponse(LlmEnvelope):
    companies: list[CompanySummaryLlm]


class PriceQuoteLlm(LlmModel):
    symbol: str
    price: float | None
    change_pct: float | None
    interpretation: str
    change: float | None
    volume: float | None


class CompanyPriceQuoteLlmResponse(LlmEnvelope):
    quotes: list[PriceQuoteLlm]
