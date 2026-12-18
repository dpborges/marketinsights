"""Provider-neutral stop-loss result models.

Python fields are snake_case; JSON and SDK dicts use camelCase aliases.
"""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class InvestmentHorizon(str, Enum):
    SHORT = "SHORT"
    MEDIUM = "MEDIUM"
    LONG = "LONG"


class CalculationModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,  # accept snake_case names in Python code and tests
        serialize_by_alias=True,  # SDK dicts and API JSON both use camelCase
        allow_inf_nan=False,
    )


class StopLoss(CalculationModel):
    price: float = Field(gt=0)
    downside_pct: float = Field(gt=0, lt=100)
    method: Literal["SUPPORT_ATR"] = "SUPPORT_ATR"


class Support(CalculationModel):
    price: float = Field(gt=0)
    strength: float = Field(ge=0, le=1)
    touches: int = Field(gt=0)


class Volatility(CalculationModel):
    atr: float = Field(ge=0)
    atr_period: int = Field(gt=0)
    atr_timeframe: Literal["DAILY", "WEEKLY"]
    buffer_multiplier: float = Field(ge=0)


class HorizonStopLoss(CalculationModel):
    stop_loss: StopLoss
    support: Support
    volatility: Volatility


class CompanyStopLoss(CalculationModel):
    symbol: str
    current_price: float = Field(gt=0)
    horizons: dict[InvestmentHorizon, HorizonStopLoss]
