"""Earnings response contracts (camelCase JSON via aliases).

Quarters always carry the anchor fields; the growth fields vary with the
`fields` query, so quarters allow extra keys (already camelCase from the SDK).
Growth values are Decimal ratios (4 places), serialized as JSON strings.
"""

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from mi_api.schemas.company import BatchSummary, CompanyItemError


class EarningsModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True
    )


class EarningsQuarter(EarningsModel):
    """Anchor fields plus the requested growth fields (e.g. "0.0525" = +5.25%)."""

    model_config = ConfigDict(extra="allow")
    symbol: str | None
    date: str | None
    fiscal_year: str | None
    period: str | None
    reported_currency: str | None


class QuarterlyEarnings(EarningsModel):
    symbol: str
    period: str
    limit: int
    quarters: list[EarningsQuarter]


class YoyGrowthScore(EarningsModel):
    symbol: str
    date: str | None
    yoy_growth_score: str | None
    yoy_growth_score_value: float | None
    revenue_trend: str
    limit: int


class QuarterlyEarningsResponse(BaseModel):
    earnings: list[QuarterlyEarnings]
    errors: list[CompanyItemError]
    summary: BatchSummary


class YoyGrowthScoreResponse(EarningsModel):
    earnings_growth: list[YoyGrowthScore]
    errors: list[CompanyItemError]
    summary: BatchSummary


class EarningsFieldGroupsResponse(EarningsModel):
    anchor_fields: list[str]
    field_groups: dict[str, list[str]]
