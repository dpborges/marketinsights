"""Technical response contracts (camelCase on the wire, snake_case in Python)."""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel

from mi_api.schemas.company import BatchSummary, CompanyItemError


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
