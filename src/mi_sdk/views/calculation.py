"""LLM views of /calculation/stop-loss and /calculation/risk-reward (input: standard JSON)."""

from __future__ import annotations

from typing import Any

from ._common import llm_envelope, money, num, safe_div


def to_llm_stop_loss(standard: dict[str, Any]) -> dict[str, Any]:
    records = []
    for company in standard.get("companies", []):
        price = num(company.get("currentPrice"))
        horizons = {}
        for name, horizon in (company.get("horizons") or {}).items():
            stop, support, vol = horizon["stopLoss"], horizon["support"], horizon["volatility"]
            atr = num(vol.get("atr"))
            atr_pct = safe_div(atr, price)
            stop_price, downside = num(stop.get("price")), num(stop.get("downsidePct"))
            support_price, strength = num(support.get("price")), num(support.get("strength"))
            touches = int(support.get("touches") or 0)
            buffer = num(vol.get("bufferMultiplier"))
            horizons[name] = {
                "stopLoss": stop_price,
                "downsidePct": downside,
                "method": stop.get("method"),
                "interpretation": (
                    f"Stop {money(stop_price)}, {downside:.2f}% below {money(price)}, set "
                    f"{buffer:g}×ATR under support {money(support_price)} (strength "
                    f"{strength:.2f}, {touches} touch{'' if touches == 1 else 'es'})."
                    if None not in (stop_price, downside, buffer, strength)
                    else f"Stop {money(stop_price)}."
                ),
                "supportPrice": support_price,
                "supportStrength": strength,
                "supportTouches": touches,
                "atr": atr,
                "atrPctOfPrice": None if atr_pct is None else round(atr_pct * 100, 2),
                "atrPeriod": vol.get("atrPeriod"),
                "bufferMultiplier": buffer,
            }
        records.append({"symbol": company["symbol"], "currentPrice": price, "horizons": horizons})
    definitions = {
        "method": "SUPPORT_ATR: stop = support price − bufferMultiplier × ATR.",
        "downsidePct": "(current price − stop) ÷ current price × 100.",
        "supportStrength": "0–1 score from how often and how recently price held the level.",
        "atrPctOfPrice": "Average True Range (daily, over atrPeriod sessions) as % of price.",
        "horizons": "SHORT, MEDIUM and LONG use different lookbacks, ATR periods and buffers.",
    }
    return llm_envelope("companies", records, definitions, standard.get("errors"))


def to_llm_risk_reward(standard: dict[str, Any]) -> dict[str, Any]:
    records = []
    for company in standard.get("companies", []):
        horizons = {}
        for name, horizon in (company.get("horizons") or {}).items():
            ratio = num(horizon.get("riskRewardRatio"))
            upside, downside = num(horizon.get("upsidePct")), num(horizon.get("downsidePct"))
            level = horizon.get("riskLevel")
            horizons[name] = {
                "riskRewardRatio": ratio,
                "riskLevel": level,
                "interpretation": (
                    f"Reward {ratio:.2f}× risk: {upside:+.2f}% to the analyst median target vs "
                    f"-{downside:.2f}% to the stop; risk level {level}."
                    if None not in (ratio, upside, downside)
                    else f"Risk level {level}."
                ),
                "stopLoss": num(horizon.get("stopLoss")),
                "upsidePct": upside,
                "downsidePct": downside,
                "risk": num(horizon.get("risk")),
                "reward": num(horizon.get("reward")),
            }
        records.append(
            {
                "symbol": company["symbol"],
                "currentPrice": num(company.get("currentPrice")),
                "targetPrice": num(company.get("targetPrice")),
                "horizons": horizons,
            }
        )
    definitions = {
        "targetPrice": "Median analyst price target.",
        "stopLoss": "The horizon's stop-loss (see /calculation/stop-loss).",
        "riskRewardRatio": "reward ÷ risk = (target − price) ÷ (price − stop).",
        "riskLevel": "By ratio: ≥ 3 very low, ≥ 2 low, ≥ 1 medium, ≥ 0.5 high, else very high.",
    }
    return llm_envelope("companies", records, definitions, standard.get("errors"))
