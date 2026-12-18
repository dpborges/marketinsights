"""Provider-neutral risk-reward result models.

Prices, amounts, ratios and percentages are Decimals quantized to two places and
serialize as JSON strings. Python fields are snake_case; JSON and SDK dicts use
camelCase aliases.
"""

from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from .stop_loss import InvestmentHorizon


class RiskLevel(str, Enum):
    """Ranked from the reward:risk ratio; a higher ratio means lower risk."""

    VERY_LOW = "very low"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    VERY_HIGH = "very high"


class RiskRewardModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,  # accept snake_case names in Python code and tests
        serialize_by_alias=True,  # SDK dicts and API JSON both use camelCase
        allow_inf_nan=False,
    )


class HorizonRiskReward(RiskRewardModel):
    stop_loss: Decimal = Field(gt=0)
    risk: Decimal = Field(gt=0)
    reward: Decimal
    risk_reward_ratio: Decimal
    upside_pct: Decimal
    downside_pct: Decimal = Field(gt=0)
    risk_level: RiskLevel


class CompanyRiskReward(RiskRewardModel):
    symbol: str
    current_price: Decimal = Field(gt=0)
    target_price: Decimal = Field(gt=0)
    horizons: dict[InvestmentHorizon, HorizonRiskReward]
