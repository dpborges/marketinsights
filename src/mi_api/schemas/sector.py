"""Public response contracts for sector endpoints."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class Performance(BaseModel):
    """Absolute and percentage performance for a period."""

    absolute_change: float | None = Field(default=None, alias="absoluteChange")
    return_pct: float = Field(alias="returnPct")

    model_config = ConfigDict(populate_by_name=True)


class RelativeStrength(BaseModel):
    """Performance relative to the SPY benchmark."""

    excess_return_pct: float = Field(alias="excessReturnPct")
    outperformed_benchmark: bool = Field(alias="outperformedBenchmark")

    model_config = ConfigDict(populate_by_name=True)


class Ranking(BaseModel):
    """Sector rankings within a requested period."""

    return_rank: int = Field(alias="returnRank")
    relative_strength_rank: int = Field(alias="relativeStrengthRank")

    model_config = ConfigDict(populate_by_name=True)


class PricePoint(BaseModel):
    """Adjusted closing price on a trading date."""

    date: str
    adjusted_close: float = Field(alias="adjustedClose")

    model_config = ConfigDict(populate_by_name=True)


class SectorPeriodSummary(BaseModel):
    """A sector's metrics for one period in a multi-period response."""

    period_code: str = Field(alias="periodCode")
    performance: Performance
    relative_strength: RelativeStrength = Field(alias="relativeStrength")
    ranking: Ranking

    model_config = ConfigDict(populate_by_name=True)


class SectorSummary(BaseModel):
    """A sector summary in either single-period or multi-period form."""

    symbol: str
    sector_code: str = Field(alias="sectorCode")
    sector_name: str = Field(alias="sectorName")
    current: PricePoint | None = None
    lookback: PricePoint | None = None
    performance: Performance | None = None
    relative_strength: RelativeStrength | None = Field(default=None, alias="relativeStrength")
    ranking: Ranking | None = None
    periods: list[SectorPeriodSummary] | None = None

    model_config = ConfigDict(populate_by_name=True)


class RequestedPeriod(BaseModel):
    """Resolved date window for a single-period response."""

    period_code: str = Field(alias="periodCode")
    requested_trading_days: int = Field(alias="requestedTradingDays")
    current_date: str = Field(alias="currentDate")
    lookback_date: str = Field(alias="lookbackDate")

    model_config = ConfigDict(populate_by_name=True)


class BenchmarkPeriod(BaseModel):
    """SPY benchmark metrics for one requested period."""

    period_code: str = Field(alias="periodCode")
    requested_trading_days: int = Field(alias="requestedTradingDays")
    current_date: str = Field(alias="currentDate")
    lookback_date: str = Field(alias="lookbackDate")
    performance: Performance

    model_config = ConfigDict(populate_by_name=True)


class Benchmark(BaseModel):
    """SPY benchmark in single-period or multi-period form."""

    symbol: str
    current_adjusted_close: float | None = Field(default=None, alias="currentAdjustedClose")
    lookback_adjusted_close: float | None = Field(default=None, alias="lookbackAdjustedClose")
    absolute_change: float | None = Field(default=None, alias="absoluteChange")
    return_pct: float | None = Field(default=None, alias="returnPct")
    periods: list[BenchmarkPeriod] | None = None

    model_config = ConfigDict(populate_by_name=True)


class SectorSummaryResponse(BaseModel):
    """Sector summary returned by the SDK workflow."""

    provider: str
    status: str
    as_of_date: str = Field(alias="asOfDate")
    period: RequestedPeriod | None = None
    benchmark: Benchmark
    requested_sector_count: int = Field(alias="requestedSectorCount")
    successful_sector_count: int = Field(alias="successfulSectorCount")
    failed_sector_count: int = Field(alias="failedSectorCount")
    sectors: list[SectorSummary]
    errors: list[dict[str, object]]

    model_config = ConfigDict(populate_by_name=True)


class LeadershipInterpretation(BaseModel):
    """Three-period classification provided by the SDK."""

    status: Literal[
        "strong_established_leader",
        "emerging_leader",
        "leader_losing_momentum",
        "early_rotation_candidate",
        "weak_sector",
        "mixed_transitional",
    ]
    supports_entry: bool = Field(alias="supportsEntry")
    reason: str

    model_config = ConfigDict(populate_by_name=True)


class SectorLeader(BaseModel):
    """A selected sector with rankings and benchmark comparison for 1M."""

    symbol: str
    sector: str
    relative_strength_rank: int = Field(alias="relativeStrengthRank", ge=1)
    return_rank: int = Field(alias="returnRank", ge=1)
    outperformed_benchmark: bool = Field(alias="outperformedBenchmark")
    interpretation: LeadershipInterpretation

    model_config = ConfigDict(populate_by_name=True)


class SectorLeadershipResponse(BaseModel):
    """Leadership results and coverage counts before top-N selection."""

    benchmark: str
    as_of_date: str = Field(alias="asOfDate")
    requested_sector_count: int = Field(alias="requestedSectorCount", ge=0)
    successful_sector_count: int = Field(alias="successfulSectorCount", ge=0)
    failed_sector_count: int = Field(alias="failedSectorCount", ge=0)
    sectors: list[SectorLeader]
    errors: list[dict[str, object]]

    model_config = ConfigDict(populate_by_name=True)


# ---------- view=llm ----------
class SectorLlmModel(BaseModel):
    """camelCase on the wire, snake_case in Python (project naming rule)."""

    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True
    )


class LlmError(SectorLlmModel):
    symbol: str | None
    message: str | None


class SectorLlmPeriod(SectorLlmModel):
    period: str
    return_pct: float | None
    excess_return_pct: float | None
    relative_strength_rank: str | None
    outperformed: bool | None


class SectorLlmRecord(SectorLlmModel):
    symbol: str
    sector: str | None
    outperformed_in: str
    interpretation: str
    periods: list[SectorLlmPeriod]


class SectorLlmBenchmark(SectorLlmModel):
    symbol: str
    return_pct_by_period: dict[str, float | None]


class SectorLlmExtreme(SectorLlmModel):
    symbol: str
    excess_return_pct: float


class SectorLlmHighlights(SectorLlmModel):
    period: str
    leader: SectorLlmExtreme
    laggard: SectorLlmExtreme
    beat_benchmark: str


class SectorSummaryLlmResponse(SectorLlmModel):
    """view=llm: sectors vs SPY, conclusions first with returns and ranks as evidence."""

    view: Literal["llm"]
    as_of_date: str | None
    benchmark: SectorLlmBenchmark
    sorted_by: str | None
    sector_count: int
    highlights: SectorLlmHighlights | None
    definitions: dict[str, str]
    sectors: list[SectorLlmRecord]
    errors: list[LlmError]


class SectorLeaderLlm(SectorLlmModel):
    rank: int
    symbol: str
    sector: str | None
    status: str
    supports_entry: bool | None
    interpretation: str
    ranks: dict[str, str | None]
    excess_return_pct: dict[str, float | None]
    outperformed_benchmark: bool | None


class SectorLeadershipLlmResponse(SectorLlmModel):
    """view=llm: leaders with the entry decision first and per-period evidence."""

    view: Literal["llm"]
    as_of_date: str | None
    benchmark: str | None
    top_n: int | None
    ranked_sector_count: int | None
    entry_candidates: list[str]
    definitions: dict[str, str | dict[str, str]]
    leaders: list[SectorLeaderLlm]
    errors: list[LlmError]
