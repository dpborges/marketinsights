"""LLM views of analyst and calculation responses (standard JSON in, LLM dict out).

Run: uv run pytest tests/sdk/test_analyst_calculation_views.py --no-cov -q
"""

from mi_sdk.views.analyst import to_llm_consensus, to_llm_targets
from mi_sdk.views.calculation import to_llm_risk_reward, to_llm_stop_loss

ERRORS = [{"symbol": "BAD", "code": "SYMBOL_NOT_FOUND", "message": "nope"}]


def test_consensus() -> None:
    standard = {
        "consensus": [
            {
                "symbol": "NVDA",
                "strongBuy": 2,
                "buy": 53,
                "hold": 24,
                "sell": 3,
                "strongSell": 0,
                "recommendation": "buy",
            },
            {
                "symbol": "NONE",
                "strongBuy": 0,
                "buy": 0,
                "hold": 0,
                "sell": 0,
                "strongSell": 0,
                "recommendation": "hold",
            },
        ],
        "errors": ERRORS,
    }
    view = to_llm_consensus(standard)
    nvda, empty = view["consensus"]
    assert (nvda["analystCount"], nvda["bullishPct"], nvda["holdPct"], nvda["bearishPct"]) == (
        82,
        67.1,
        29.3,
        3.7,
    )
    assert nvda["interpretation"] == (
        "55 of 82 analysts (67.1%) rate Buy or better, 24 Hold, 3 (3.7%) Sell or worse; "
        "consensus buy."
    )
    assert (
        empty["bullishPct"] is None and empty["interpretation"] == "No analyst ratings available."
    )
    assert view["errors"] == [{"symbol": "BAD", "message": "nope"}] and view["view"] == "llm"


def test_targets() -> None:
    view = to_llm_targets(
        {
            "priceTargets": [
                {"symbol": "NVDA", "high": 465.0, "low": 78.0, "median": 230.0, "consensus": 246.18}
            ],
            "errors": [],
        }
    )
    (record,) = view["priceTargets"]
    assert record["dispersionPct"] == 168.3 and record["medianTarget"] == 230.0
    assert record["interpretation"].endswith("analysts disagree widely.")
    assert "risk-reward" in view["definitions"]["note"]


STOP = {
    "companies": [
        {
            "symbol": "MSFT",
            "currentPrice": 458.76,
            "horizons": {
                "MEDIUM": {
                    "stopLoss": {"price": 430.98, "downsidePct": 6.06, "method": "SUPPORT_ATR"},
                    "support": {"price": 442.4, "strength": 0.747, "touches": 2},
                    "volatility": {
                        "atr": 15.23,
                        "atrPeriod": 20,
                        "atrTimeframe": "DAILY",
                        "bufferMultiplier": 0.75,
                    },
                }
            },
        }
    ],
    "errors": [],
    "summary": {"requested": 1, "successful": 1, "failed": 0},
}


def test_stop_loss() -> None:
    view = to_llm_stop_loss(STOP)
    medium = view["companies"][0]["horizons"]["MEDIUM"]
    assert medium["atrPctOfPrice"] == 3.32 and medium["supportTouches"] == 2
    assert medium["interpretation"] == (
        "Stop $430.98, 6.06% below $458.76, set 0.75×ATR under support $442.40 "
        "(strength 0.75, 2 touches)."
    )
    assert "summary" not in view


def test_risk_reward_from_decimal_strings() -> None:
    view = to_llm_risk_reward(
        {
            "companies": [
                {
                    "symbol": "NVDA",
                    "currentPrice": "141.44",
                    "targetPrice": "230.00",
                    "horizons": {
                        "SHORT": {
                            "stopLoss": "113.66",
                            "risk": "27.78",
                            "reward": "88.56",
                            "riskRewardRatio": "3.19",
                            "upsidePct": "62.61",
                            "downsidePct": "19.64",
                            "riskLevel": "very low",
                        }
                    },
                }
            ],
            "errors": [],
        }
    )
    record = view["companies"][0]
    assert record["targetPrice"] == 230.0 and isinstance(record["currentPrice"], float)
    assert record["horizons"]["SHORT"]["interpretation"] == (
        "Reward 3.19× risk: +62.61% to the analyst median target vs -19.64% to the stop; "
        "risk level very low."
    )
