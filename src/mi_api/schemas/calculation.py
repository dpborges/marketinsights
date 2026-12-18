"""Stop-loss and risk-reward response contracts using the SDK's domain models."""

from pydantic import BaseModel

from mi_api.schemas.company import BatchSummary, CompanyItemError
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
