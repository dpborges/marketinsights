"""Standard and LLM views of TechnicalService.get_volume_analysis results.

Both views are pure transforms of the same canonical result, so the analysis
runs once and can be cached regardless of the view. Records are flattened to
one per (symbol, period).
"""

from __future__ import annotations

from typing import Any

from ..domain.response_view import ResponseView
from ..services.volume_calculations import (
    OBV_TREND_THRESHOLD_PCT,
    PRICE_TREND_THRESHOLD_PCT,
    SIGNALS,
    VOLUME_BANDS,
)

_STATUS_NOTES = {
    "insufficient_history": "Not enough trading history for this period plus its baseline.",
    "not_meaningful": "Volume is missing or zero in the window, so ratios are not meaningful.",
}
_TREND_WORDS = {"RISING": "rising", "FALLING": "falling", "FLAT": "flat"}


def _records(result: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [
        (item["symbol"], period)
        for item in result.get("volumeAnalysis", [])
        for period in item["periods"]
    ]


def to_standard(result: dict[str, Any]) -> dict[str, Any]:
    """Full numbers per (symbol, period): volume, OBV, price, trends and the signal."""
    analyses = []
    for symbol, period in _records(result):
        volume, obv, price = period["volume"], period["obv"], period["price"]
        analyses.append(
            {
                "symbol": symbol,
                "period": period["period"],
                "status": period["status"],
                "tradingDays": period["tradingDays"],
                "startDate": period["startDate"],
                "endDate": period["endDate"],
                "price": {
                    "startPrice": price["startPrice"],
                    "endPrice": price["endPrice"],
                    "changePct": price["changePct"],
                },
                "volume": {
                    **volume,
                    "baselineStartDate": period["baselineStartDate"],
                    "baselineEndDate": period["baselineEndDate"],
                },
                "obv": dict(obv),
                "priceTrend": price["trend"],
                "volumeSignal": period["volumeSignal"],
            }
        )
    return {
        "view": ResponseView.STANDARD.value,
        "asOfDate": result["asOfDate"],
        "baselineDays": result["baselineDays"],
        "analyses": analyses,
        "errors": result.get("errors", []),
        "summary": result.get("summary"),
    }


def definitions(baseline_days: int) -> dict[str, Any]:
    """Metric meanings and thresholds, sent once per LLM response."""
    bands = sorted(VOLUME_BANDS)
    band_text = ", ".join(
        f"{label} {'≥ ' + format(floor, '.2f') if floor else '< ' + format(bands[1][0], '.2f')}"
        for floor, label in bands
    )
    return {
        "window": (
            f"Each period is its last N trading sessions; the baseline is the {baseline_days} "
            "sessions immediately before the period (no overlap)."
        ),
        "relativeVolume": (
            "Period average daily volume ÷ baseline average daily volume (1.35 = 35% above normal)."
        ),
        "volumeChangePct": "(relativeVolume − 1) × 100.",
        "aboveAverageDays": "Sessions in the period with volume above the baseline average.",
        "volumeClassification": f"By relativeVolume: {band_text}.",
        "priceTrend": (
            "Change from the last baseline close to the last period close: "
            f"RISING > +{PRICE_TREND_THRESHOLD_PCT:.1f}%, FALLING < "
            f"-{PRICE_TREND_THRESHOLD_PCT:.1f}%, else FLAT. Closes are not dividend-adjusted."
        ),
        "obvTrend": (
            "On-Balance Volume change over the period as % of the period's total volume: "
            f"RISING > +{OBV_TREND_THRESHOLD_PCT:.0f}%, FALLING < "
            f"-{OBV_TREND_THRESHOLD_PCT:.0f}%, else FLAT."
        ),
        "signals": dict(SIGNALS),
    }


def interpretation(record: dict[str, Any], baseline_days: int) -> str:
    """One deterministic sentence summarizing the evidence and the signal."""
    price, volume, obv = record["price"], record["volume"], record["obv"]
    n = record["tradingDays"]
    change = price["changePct"]
    if change is None:
        move = "Price change is not available"
    elif price["trend"] == "FLAT":
        move = f"Price was roughly flat ({change:+.1f}%)"
    else:
        move = f"Price {'rose' if change > 0 else 'fell'} {abs(change):.1f}%"
    conclusion = SIGNALS[record["volumeSignal"]]
    conclusion = conclusion.split(": ", 1)[-1]
    conclusion = conclusion[0].upper() + conclusion[1:]
    return (
        f"{move} over {n} sessions on {volume['relativeVolume']:.2f}× its "
        f"{baseline_days}-session baseline volume ({volume['aboveAverageDays']} of {n} days "
        f"above average), with OBV {_TREND_WORDS.get(obv['trend'] or '', 'unclear')}. "
        f"{conclusion}"
    )


def to_llm(result: dict[str, Any]) -> dict[str, Any]:
    """Analysis-first records with the evidence needed to check each conclusion.

    Raw share counts and OBV levels are dropped (large, not interpretable on
    their own); ratios, percentages, trends and a one-line interpretation stay.
    """
    baseline_days = result["baselineDays"]
    analyses = []
    for symbol, period in _records(result):
        if period["status"] != "ok":
            analyses.append(
                {
                    "symbol": symbol,
                    "period": period["period"],
                    "sessions": period["tradingDays"],
                    "status": period["status"],
                    "note": _STATUS_NOTES.get(period["status"], period["status"]),
                }
            )
            continue
        volume, obv, price = period["volume"], period["obv"], period["price"]
        analyses.append(
            {
                "symbol": symbol,
                "period": period["period"],
                "sessions": period["tradingDays"],
                "signal": period["volumeSignal"],
                "interpretation": interpretation(period, baseline_days),
                "priceTrend": price["trend"],
                "priceChangePct": price["changePct"],
                "volumeClassification": volume["classification"],
                "relativeVolume": volume["relativeVolume"],
                "volumeChangePct": volume["volumeChangePct"],
                "aboveAverageDays": f"{volume['aboveAverageDays']} of {period['tradingDays']}",
                "aboveAverageDaysPct": volume["aboveAverageDaysPct"],
                "obvTrend": obv["trend"],
                "obvChangePctOfVolume": obv["changePctOfVolume"],
            }
        )
    return {
        "view": ResponseView.LLM.value,
        "asOfDate": result["asOfDate"],
        "baselineDays": baseline_days,
        "definitions": definitions(baseline_days),
        "analyses": analyses,
        "errors": [
            {"symbol": error["symbol"], "message": error["message"]}
            for error in result.get("errors", [])
        ],
    }


def render(result: dict[str, Any], view: ResponseView) -> dict[str, Any]:
    """Map a canonical result to the requested view."""
    return to_llm(result) if view is ResponseView.LLM else to_standard(result)
