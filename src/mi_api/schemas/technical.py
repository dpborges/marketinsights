"""Technical response contracts (camelCase on the wire, snake_case in Python)."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from mi_api.schemas.company import BatchSummary, CompanyItemError
from mi_api.schemas.views import LlmEnvelope


class TechnicalModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True
    )


class BenchmarkPeriod(TechnicalModel):
    """Benchmark return over one period; prices are Decimals serialized as strings."""

    period: str
    start_date: str
    end_date: str
    start_price: Decimal
    end_price: Decimal
    return_pct: float | None


class RelativeStrengthPeriod(TechnicalModel):
    """One stock vs the benchmark over one period.

    status is "ok", "insufficient_history" (the stock has no close on or before
    the period start) or "not_meaningful" (a non-positive price); values are
    null unless status is "ok".
    """

    period: str
    status: Literal["ok", "insufficient_history", "not_meaningful"]
    start_date: str | None
    end_date: str | None
    start_price: Decimal | None
    end_price: Decimal | None
    return_pct: float | None
    excess_return_pct: float | None
    rs_ratio: float | None
    outperformed_benchmark: bool | None


class Benchmark(TechnicalModel):
    symbol: str
    periods: list[BenchmarkPeriod]


class SymbolRelativeStrength(TechnicalModel):
    symbol: str
    periods: list[RelativeStrengthPeriod]


class RelativeStrengthResponse(TechnicalModel):
    as_of_date: str
    benchmark: Benchmark
    relative_strength: list[SymbolRelativeStrength]
    errors: list[CompanyItemError]
    summary: BatchSummary


# ---------- volume analysis ----------
class VolumePrice(TechnicalModel):
    start_price: Decimal | None
    end_price: Decimal | None
    change_pct: float | None


class VolumeStats(TechnicalModel):
    average_daily_volume: int | None
    baseline_average_volume: int | None
    baseline_days: int
    baseline_start_date: str | None
    baseline_end_date: str | None
    relative_volume: float | None
    volume_change_pct: float | None
    above_average_days: int | None
    above_average_days_pct: float | None
    classification: str | None


class ObvStats(TechnicalModel):
    start_value: int | None
    end_value: int | None
    change_pct_of_volume: float | None
    trend: str | None


class VolumeAnalysisRecord(TechnicalModel):
    """One (symbol, period); metrics are null unless status is "ok"."""

    symbol: str
    period: str
    status: Literal["ok", "insufficient_history", "not_meaningful"]
    trading_days: int
    start_date: str | None
    end_date: str | None
    price: VolumePrice
    volume: VolumeStats
    obv: ObvStats
    price_trend: str | None
    volume_signal: str | None


class VolumeAnalysisStandardResponse(TechnicalModel):
    view: Literal["standard"]
    as_of_date: str
    baseline_days: int
    analyses: list[VolumeAnalysisRecord]
    errors: list[CompanyItemError]
    summary: BatchSummary


class VolumeAnalysisLlmRecord(TechnicalModel):
    """Analysis first: signal and a one-line interpretation, then the evidence."""

    symbol: str
    period: str
    sessions: int
    signal: str
    interpretation: str
    price_trend: str | None
    price_change_pct: float | None
    volume_classification: str | None
    relative_volume: float | None
    volume_change_pct: float | None
    above_average_days: str
    above_average_days_pct: float | None
    obv_trend: str | None
    obv_change_pct_of_volume: float | None


class VolumeAnalysisLlmStatusRecord(TechnicalModel):
    """A period that could not be analyzed, with the reason."""

    symbol: str
    period: str
    sessions: int
    status: Literal["insufficient_history", "not_meaningful"]
    note: str


class VolumeAnalysisLlmError(TechnicalModel):
    symbol: str
    message: str


class VolumeAnalysisLlmResponse(TechnicalModel):
    view: Literal["llm"]
    as_of_date: str
    baseline_days: int
    definitions: dict[str, str | dict[str, str]]
    analyses: list[VolumeAnalysisLlmRecord | VolumeAnalysisLlmStatusRecord]
    errors: list[VolumeAnalysisLlmError]


class RelativeStrengthLlmPeriod(TechnicalModel):
    period: str
    status: str | None = None
    return_pct: float | None = None
    benchmark_return_pct: float | None = None
    excess_return_pct: float | None = None
    rs_ratio: float | None = None
    outperformed: bool | None = None


class RelativeStrengthLlm(TechnicalModel):
    symbol: str
    outperformed_in: str
    interpretation: str
    periods: list[RelativeStrengthLlmPeriod]


class RelativeStrengthLlmBenchmark(TechnicalModel):
    symbol: str
    return_pct_by_period: dict[str, float | None]


class RelativeStrengthLlmResponse(LlmEnvelope):
    as_of_date: str | None
    benchmark: RelativeStrengthLlmBenchmark
    relative_strength: list[RelativeStrengthLlm]


# ---------- RSI ----------
class RsiPoint(TechnicalModel):
    date: str
    close: Decimal
    rsi: float | None


class SymbolRsi(TechnicalModel):
    """Wilder RSI for one symbol; metrics are null unless status is "ok"."""

    symbol: str
    status: Literal["ok", "insufficient_history", "not_meaningful"]
    date: str | None
    close: Decimal | None
    rsi: float | None
    previous_rsi: float | None
    rsi_change: float | None
    rsi_trend: Literal["RISING", "FALLING", "FLAT"] | None
    zone: str | None
    momentum: Literal["BULLISH", "BEARISH"] | None
    overbought: bool | None
    oversold: bool | None
    history: list[RsiPoint]


class RsiResponse(TechnicalModel):
    as_of_date: str
    period_length: int
    timeframe: str
    rsi: list[SymbolRsi]
    errors: list[CompanyItemError]
    summary: BatchSummary


class RsiLlmStock(TechnicalModel):
    symbol: str
    rsi: float | None = None
    previous_rsi: float | None = None
    rsi_trend: str | None = None
    momentum: str | None = None
    zone: str | None = None
    overbought: bool | None = None
    oversold: bool | None = None
    interpretation: str | None = None
    rsi5_sessions_ago: float | None = Field(default=None, alias="rsi5SessionsAgo")
    date: str | None = None
    status: str | None = None
    note: str | None = None


class RsiLlmResponse(LlmEnvelope):
    as_of_date: str | None
    period_length: int
    timeframe: str
    stocks: list[RsiLlmStock]
