"""Earnings response contracts (camelCase JSON via aliases).

Quarters always carry the anchor fields; the growth fields vary with the
`fields` query, so quarters allow extra keys (already camelCase from the SDK).
Growth values are Decimal ratios (4 places), serialized as JSON strings.
Estimates carry EPS and revenue actuals/estimates/diffs as Decimal strings and
surprises as Decimal ratios (4 places, diff / |estimate|).
"""

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from mi_api.schemas.company import BatchSummary, CompanyItemError
from mi_api.schemas.views import LlmEnvelope, LlmModel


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


class EarningsEstimateQuarter(EarningsModel):
    """One reported quarter: actual vs. estimated EPS and revenue."""

    date: str | None
    eps_actual: Decimal | None
    eps_estimated: Decimal | None
    eps_diff: Decimal | None
    eps_surprise: Decimal | None
    eps_status: Literal["beat", "miss", "meet", "pending"]
    revenue_actual: Decimal | None
    revenue_estimated: Decimal | None
    revenue_diff: Decimal | None
    revenue_surprise: Decimal | None
    revenue_status: Literal["beat", "miss", "meet", "pending"]
    overall_status: Literal["doubleBeat", "doubleMiss", "split", "pending"]
    last_updated: str | None


class EarningsEstimates(EarningsModel):
    symbol: str
    period: Literal["quarter"]
    limit: int
    quarters: list[EarningsEstimateQuarter]


class EarningsEstimatesResponse(EarningsModel):
    actual_vs_estimates: list[EarningsEstimates]
    errors: list[CompanyItemError]
    summary: BatchSummary


class EarningsSurpriseSummary(EarningsModel):
    """Surprise % as Decimal percent strings ("7.63" = +7.63%); streaks count strict beats."""

    symbol: str
    limit: int
    quarters_evaluated: int
    as_of_date: str | None
    latest_eps_surprise_pct: Decimal | None
    latest_revenue_surprise_pct: Decimal | None
    average_eps_surprise_pct: Decimal | None
    average_revenue_surprise_pct: Decimal | None
    consecutive_eps_beats: int
    eps_beat_streak_capped: bool
    consecutive_revenue_beats: int
    revenue_beat_streak_capped: bool


class EarningsSurpriseSummaryResponse(EarningsModel):
    surprise_summary: list[EarningsSurpriseSummary]
    errors: list[CompanyItemError]
    summary: BatchSummary


class EarningsFieldGroupsResponse(EarningsModel):
    anchor_fields: list[str]
    field_groups: dict[str, list[str]]


# ---------- view=llm ----------
class QuarterlyEarningsLlm(LlmModel):
    symbol: str
    interpretation: str
    currency: str | None
    # Rows keep dynamic growth keys (one per requested field), e.g. revenueGrowthPct.
    quarters: list[dict[str, Any]]


class QuarterlyEarningsLlmResponse(LlmEnvelope):
    earnings: list[QuarterlyEarningsLlm]


class YoyGrowthScoreLlm(LlmModel):
    symbol: str
    band: str | None
    score: float | None
    revenue_trend: str | None
    interpretation: str
    latest_quarter_date: str | None
    quarters_scored: int | None


class YoyGrowthScoreLlmResponse(LlmEnvelope):
    earnings_growth: list[YoyGrowthScoreLlm]


class SurpriseSummaryLlm(LlmModel):
    symbol: str
    interpretation: str
    latest_report_date: str | None
    quarters_evaluated: int
    latest_eps_surprise_pct: float | None
    latest_revenue_surprise_pct: float | None
    average_eps_surprise_pct: float | None
    average_revenue_surprise_pct: float | None
    consecutive_eps_beats: int | None
    eps_streak_capped: bool | None
    consecutive_revenue_beats: int | None
    revenue_streak_capped: bool | None


class EarningsSurpriseSummaryLlmResponse(LlmEnvelope):
    surprise_summary: list[SurpriseSummaryLlm]


class EstimateQuarterLlm(LlmModel):
    date: str | None
    overall_status: str | None
    eps_actual: float | None
    eps_estimated: float | None
    eps_surprise_pct: float | None
    revenue_actual_b: float | None
    revenue_estimated_b: float | None
    revenue_surprise_pct: float | None


class ActualVsEstimatesLlm(LlmModel):
    symbol: str
    beats: str
    interpretation: str
    quarters: list[EstimateQuarterLlm]


class EarningsEstimatesLlmResponse(LlmEnvelope):
    actual_vs_estimates: list[ActualVsEstimatesLlm]
