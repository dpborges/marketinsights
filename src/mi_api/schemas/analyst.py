"""Validated analyst API response contracts.

Python fields are snake_case; JSON uses camelCase aliases.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from mi_api.schemas.views import LlmEnvelope, LlmModel

Count = Annotated[int, Field(ge=0, strict=True)]
Price = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class AnalystModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, serialize_by_alias=True
    )


class AnalystError(AnalystModel):
    symbol: str
    code: str
    message: str


class AnalystConsensus(AnalystModel):
    symbol: str
    strong_buy: Count
    buy: Count
    hold: Count
    sell: Count
    strong_sell: Count
    recommendation: Literal["strongBuy", "buy", "hold", "sell", "strongSell"]


class AnalystPriceTarget(AnalystModel):
    symbol: str
    high: Price
    low: Price
    median: Price
    consensus: Price


class AnalystConsensusResponse(AnalystModel):
    consensus: list[AnalystConsensus]
    errors: list[AnalystError]


class AnalystTargetsResponse(AnalystModel):
    price_targets: list[AnalystPriceTarget]
    errors: list[AnalystError]


# ---------- view=llm ----------
class AnalystConsensusLlm(LlmModel):
    symbol: str
    recommendation: str | None
    bullish_pct: float | None
    interpretation: str
    analyst_count: int
    hold_pct: float | None
    bearish_pct: float | None
    ratings: dict[str, int]


class AnalystConsensusLlmResponse(LlmEnvelope):
    consensus: list[AnalystConsensusLlm]


class AnalystTargetLlm(LlmModel):
    symbol: str
    median_target: float | None
    interpretation: str
    consensus_target: float | None
    high_target: float | None
    low_target: float | None
    dispersion_pct: float | None


class AnalystTargetsLlmResponse(LlmEnvelope):
    price_targets: list[AnalystTargetLlm]
