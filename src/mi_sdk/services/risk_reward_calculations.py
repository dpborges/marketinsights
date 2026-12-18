"""Pure risk-reward calculations for a long position: sync, no I/O."""

from decimal import ROUND_HALF_UP, Decimal

from pydantic import ValidationError

from ..domain.models.risk_reward import HorizonRiskReward, RiskLevel
from .exceptions import MarketDataError
from .stop_loss_calculations import calculation_error

CENT = Decimal("0.01")
HUNDRED = Decimal(100)

# Lower bound of each band on the unrounded reward:risk ratio, best first.
RISK_LEVEL_THRESHOLDS: tuple[tuple[Decimal, RiskLevel], ...] = (
    (Decimal("3.0"), RiskLevel.VERY_LOW),
    (Decimal("2.0"), RiskLevel.LOW),
    (Decimal("1.0"), RiskLevel.MEDIUM),
    (Decimal("0.5"), RiskLevel.HIGH),
)


def classify_risk_level(ratio: Decimal) -> RiskLevel:
    """>=3 very low, >=2 low, >=1 medium, >=0.5 high, otherwise very high."""
    for threshold, level in RISK_LEVEL_THRESHOLDS:
        if ratio >= threshold:
            return level
    return RiskLevel.VERY_HIGH


def _cents(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def _invalid_stop(price: Decimal, stop: Decimal, relation: str) -> MarketDataError:
    """Per-symbol error: a long position needs its stop below the current price."""
    return calculation_error(
        f"INVALID_STOP_LOSS: stop loss {_cents(stop)} {relation} the current price "
        f"{_cents(price)} for a long position.",
        "INVALID_STOP_LOSS",
    )


def calculate_risk_reward(price: Decimal, target: Decimal, stop: Decimal) -> HorizonRiskReward:
    """Risk = price - stop, reward = target - price, ratio = reward / risk.

    Full precision is kept for the ratio and the risk level; output fields are
    rounded half-up to two places. A target below the price gives a negative
    reward and ratio. A stop at or above the price is a per-symbol error.
    """
    if price <= 0 or target <= 0 or stop <= 0:
        raise calculation_error("Prices must be positive.", "INVALID_PRICE_DATA")
    risk = price - stop
    if risk <= 0:
        raise _invalid_stop(price, stop, "is at or above")
    reward = target - price
    ratio = reward / risk
    try:
        return HorizonRiskReward(
            stop_loss=_cents(stop),
            risk=_cents(risk),
            reward=_cents(reward),
            risk_reward_ratio=_cents(ratio),
            upside_pct=_cents(reward / price * HUNDRED),
            downside_pct=_cents(risk / price * HUNDRED),
            risk_level=classify_risk_level(ratio),
        )
    except ValidationError:
        # e.g. a stop within half a cent of the price rounds risk to 0.00.
        raise _invalid_stop(price, stop, "is too close to") from None
