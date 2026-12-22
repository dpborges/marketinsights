"""LLM view of /technical/rsi (input: the standard JSON)."""

from __future__ import annotations

from typing import Any

from ..services.rsi_calculations import (
    MOMENTUM_MIDLINE,
    OVERBOUGHT_ABOVE,
    OVERSOLD_BELOW,
    TREND_THRESHOLD,
    ZONE_MEANINGS,
)
from ._common import llm_envelope, num

_NOTES = {
    "insufficient_history": "Not enough completed sessions to compute RSI for this period.",
    "not_meaningful": "Price was flat over the window, so RSI is undefined.",
}
_TREND_WORDS = {"RISING": "up from", "FALLING": "down from", "FLAT": "little changed from"}


def _interpretation(record: dict[str, Any], period: int | None) -> str:
    rsi, previous = num(record.get("rsi")), num(record.get("previousRsi"))
    meaning = ZONE_MEANINGS.get(record.get("zone") or "", "").split(": ", 1)[-1].rstrip(".")
    move = (
        f", {_TREND_WORDS.get(record.get('rsiTrend') or '', 'vs')} {previous:.2f}"
        if previous is not None
        else ""
    )
    extreme = record.get("overbought") or record.get("oversold")
    suffix = "" if extreme else "; neither overbought nor oversold"
    return f"RSI({period}) {rsi:.2f}{move}: {meaning}{suffix}."


def to_llm(standard: dict[str, Any]) -> dict[str, Any]:
    period = standard.get("periodLength")
    stocks = []
    for record in standard.get("rsi", []):
        if record.get("status") != "ok":
            stocks.append(
                {
                    "symbol": record["symbol"],
                    "status": record.get("status"),
                    "note": _NOTES.get(record.get("status") or "", record.get("status")),
                }
            )
            continue
        history = record.get("history") or []
        five_ago = num(history[-6]["rsi"]) if len(history) >= 6 else None
        stocks.append(
            {
                "symbol": record["symbol"],
                "rsi": num(record.get("rsi")),
                "previousRsi": num(record.get("previousRsi")),
                "rsiTrend": record.get("rsiTrend"),
                "momentum": record.get("momentum"),
                "zone": record.get("zone"),
                "overbought": record.get("overbought"),
                "oversold": record.get("oversold"),
                "interpretation": _interpretation(record, period),
                "rsi5SessionsAgo": five_ago,
                "date": record.get("date"),
            }
        )
    definitions = {
        "rsi": (
            f"Wilder's Relative Strength Index over {period} daily sessions of dividend-adjusted "
            "closes, completed sessions only (0–100)."
        ),
        "zones": dict(ZONE_MEANINGS),
        "momentum": f"BULLISH when RSI ≥ {MOMENTUM_MIDLINE:g}, else BEARISH.",
        "overbought": f"RSI > {OVERBOUGHT_ABOVE:g}; oversold: RSI < {OVERSOLD_BELOW:g}.",
        "rsiTrend": (
            f"Change vs the previous session's RSI: > +{TREND_THRESHOLD:g} point RISING, "
            f"< -{TREND_THRESHOLD:g} FALLING, else FLAT."
        ),
        "caution": "Zones are interpretive thresholds, not guaranteed reversal signals.",
    }
    return llm_envelope(
        "stocks",
        stocks,
        definitions,
        standard.get("errors"),
        asOfDate=standard.get("asOfDate"),
        periodLength=period,
        timeframe=standard.get("timeframe"),
    )
