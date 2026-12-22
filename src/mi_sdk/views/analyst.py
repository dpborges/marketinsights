"""LLM views of /analyst/consensus and /analyst/targets (input: the standard JSON)."""

from __future__ import annotations

from typing import Any

from ._common import llm_envelope, money, num, safe_div

_RATINGS = ("strongBuy", "buy", "hold", "sell", "strongSell")


def _pct(part: int, total: int) -> float | None:
    share = safe_div(part, total)
    return None if share is None else round(share * 100, 1)


def to_llm_consensus(standard: dict[str, Any]) -> dict[str, Any]:
    records = []
    for item in standard.get("consensus", []):
        counts = {rating: int(item.get(rating) or 0) for rating in _RATINGS}
        total = sum(counts.values())
        bullish = counts["strongBuy"] + counts["buy"]
        bearish = counts["sell"] + counts["strongSell"]
        bullish_pct, bearish_pct = _pct(bullish, total), _pct(bearish, total)
        if total:
            text = (
                f"{bullish} of {total} analysts ({bullish_pct:.1f}%) rate Buy or better, "
                f"{counts['hold']} Hold, {bearish} ({bearish_pct:.1f}%) Sell or worse; "
                f"consensus {item.get('recommendation')}."
            )
        else:
            text = "No analyst ratings available."
        records.append(
            {
                "symbol": item["symbol"],
                "recommendation": item.get("recommendation"),
                "bullishPct": bullish_pct,
                "interpretation": text,
                "analystCount": total,
                "holdPct": _pct(counts["hold"], total),
                "bearishPct": bearish_pct,
                "ratings": counts,
            }
        )
    definitions = {
        "bullishPct": "Share of analysts rating Strong Buy or Buy, in %.",
        "bearishPct": "Share of analysts rating Sell or Strong Sell, in %.",
        "recommendation": "FMP's overall consensus rating.",
    }
    return llm_envelope("consensus", records, definitions, standard.get("errors"))


def to_llm_targets(standard: dict[str, Any]) -> dict[str, Any]:
    records = []
    for item in standard.get("priceTargets", []):
        high, low = num(item.get("high")), num(item.get("low"))
        median, consensus = num(item.get("median")), num(item.get("consensus"))
        spread = None if high is None or low is None else high - low
        dispersion = safe_div(spread, median)
        dispersion_pct = None if dispersion is None else round(dispersion * 100, 1)
        if dispersion_pct is None:
            agreement = "dispersion not available"
        elif dispersion_pct >= 100:
            agreement = "analysts disagree widely"
        elif dispersion_pct >= 50:
            agreement = "moderate disagreement"
        else:
            agreement = "targets fairly tight"
        records.append(
            {
                "symbol": item["symbol"],
                "medianTarget": median,
                "interpretation": (
                    f"Median target {money(median)} (mean {money(consensus)}); range "
                    f"{money(low)}–{money(high)}, a spread of "
                    f"{'n/a' if dispersion_pct is None else f'{dispersion_pct:.1f}%'} of the "
                    f"median: {agreement}."
                ),
                "consensusTarget": consensus,
                "highTarget": high,
                "lowTarget": low,
                "dispersionPct": dispersion_pct,
            }
        )
    definitions = {
        "medianTarget": "Median analyst 12-month price target.",
        "consensusTarget": "Mean (consensus) analyst price target.",
        "dispersionPct": (
            "(high − low) ÷ median × 100: how far apart analysts are. ≥ 100% wide, "
            "50–100% moderate, < 50% tight."
        ),
        "note": "Upside vs the current price is not included; see /calculation/risk-reward.",
    }
    return llm_envelope("priceTargets", records, definitions, standard.get("errors"))
