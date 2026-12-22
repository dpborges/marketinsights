"""Stop-loss and risk-reward response contracts using the SDK's domain models."""

from pydantic import BaseModel

from mi_api.schemas.company import BatchSummary, CompanyItemError
from mi_api.schemas.views import LlmEnvelope, LlmModel
from mi_sdk.domain.models.risk_reward import CompanyRiskReward
from mi_sdk.domain.models.stop_loss import CompanyStopLoss


class StopLossResponse(BaseModel):
    companies: list[CompanyStopLoss]
    errors: list[CompanyItemError]
    summary: BatchSummary


class RiskRewardResponse(BaseModel):
    """Prices, amounts, ratios and percentages serialize as 2-decimal strings."""

    companies: list[CompanyRiskReward]
    errors: list[CompanyItemError]
    summary: BatchSummary


# ---------- view=llm ----------
class StopLossHorizonLlm(LlmModel):
    stop_loss: float | None
    downside_pct: float | None
    method: str | None
    interpretation: str
    support_price: float | None
    support_strength: float | None
    support_touches: int
    atr: float | None
    atr_pct_of_price: float | None
    atr_period: int | None
    buffer_multiplier: float | None


class StopLossLlm(LlmModel):
    symbol: str
    current_price: float | None
    horizons: dict[str, StopLossHorizonLlm]


class StopLossLlmResponse(LlmEnvelope):
    companies: list[StopLossLlm]


class RiskRewardHorizonLlm(LlmModel):
    risk_reward_ratio: float | None
    risk_level: str | None
    interpretation: str
    stop_loss: float | None
    upside_pct: float | None
    downside_pct: float | None
    risk: float | None
    reward: float | None


class RiskRewardLlm(LlmModel):
    symbol: str
    current_price: float | None
    target_price: float | None
    horizons: dict[str, RiskRewardHorizonLlm]


class RiskRewardLlmResponse(LlmEnvelope):
    companies: list[RiskRewardLlm]
