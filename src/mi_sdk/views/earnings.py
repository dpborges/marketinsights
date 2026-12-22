"""LLM views of the earnings routes (input: the standard JSON)."""

from __future__ import annotations

import re
from typing import Any

from ..services.earnings_growth_score import ACCEL_THRESHOLD, GROWTH_BANDS
from ._common import llm_envelope, num, ratio_pct, signed_pct

TREND_GAP_PP = 1.0  # latest vs prior-quarter average, in percentage points


def growth_key(field: str) -> str:
    """growthRevenue -> revenueGrowthPct, growthEPSDiluted -> epsDilutedGrowthPct."""
    name = field[len("growth") :] if field.startswith("growth") else field
    match = re.match(r"[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]", name)
    if match:
        name = match.group(0).lower() + name[match.end() :]
    return f"{name}GrowthPct"


def _fiscal(quarter: dict[str, Any]) -> str | None:
    period, year = quarter.get("period"), quarter.get("fiscalYear")
    return f"{period} FY{year}" if period and year else None


def to_llm_quarterly(standard: dict[str, Any]) -> dict[str, Any]:
    records = []
    for item in standard.get("earnings", []):
        quarters = sorted(item.get("quarters", []), key=lambda q: q.get("date") or "", reverse=True)
        rows = []
        for quarter in quarters:
            row: dict[str, Any] = {"fiscalPeriod": _fiscal(quarter), "date": quarter.get("date")}
            for field, value in quarter.items():
                if field.startswith("growth"):
                    row[growth_key(field)] = ratio_pct(value)
            rows.append(row)
        records.append(
            {
                "symbol": item["symbol"],
                "interpretation": _quarterly_text(item["symbol"], rows),
                "currency": quarters[0].get("reportedCurrency") if quarters else None,
                "quarters": rows,
            }
        )
    definitions = {
        "growthPct": (
            "Quarter-over-quarter change vs the previous fiscal quarter, in % "
            "(FMP income-statement growth); not year over year."
        ),
        "grossProfitRatioGrowthPct": "Relative change in gross margin vs the previous quarter, in %.",
        "trend": (
            f"Latest revenue growth vs the average of the earlier quarters shown: more than "
            f"{TREND_GAP_PP:g} pp higher = accelerating, lower = decelerating, else steady."
        ),
    }
    return llm_envelope("earnings", records, definitions, standard.get("errors"))


def _quarterly_text(symbol: str, rows: list[dict[str, Any]]) -> str:
    if not rows:
        return f"No quarterly growth data for {symbol}."
    latest = rows[0]
    key = (
        "revenueGrowthPct"
        if "revenueGrowthPct" in latest
        else next((k for k in latest if k.endswith("GrowthPct")), None)
    )
    if key is None:
        return f"No growth fields returned for {symbol}."
    label = key.removesuffix("GrowthPct")
    parts = [f"{latest['fiscalPeriod'] or latest['date']}: {label} {signed_pct(latest[key])} QoQ"]
    if "epsDilutedGrowthPct" in latest and key != "epsDilutedGrowthPct":
        parts.append(f"diluted EPS {signed_pct(latest['epsDilutedGrowthPct'])}")
    earlier = [row[key] for row in rows[1:] if row.get(key) is not None]
    if latest[key] is not None and earlier:
        average = sum(earlier) / len(earlier)
        gap = latest[key] - average
        trend = (
            "accelerating"
            if gap > TREND_GAP_PP
            else "decelerating"
            if gap < -TREND_GAP_PP
            else "steady"
        )
        parts.append(
            f"{label} growth {trend} vs the prior {len(earlier)}-quarter average of {average:+.2f}%"
        )
    return "; ".join(parts) + "."


def to_llm_yoy_score(standard: dict[str, Any]) -> dict[str, Any]:
    records = []
    for item in standard.get("earningsGrowth", []):
        score, band, trend = (
            num(item.get("yoyGrowthScoreValue")),
            item.get("yoyGrowthScore"),
            item.get("revenueTrend"),
        )
        records.append(
            {
                "symbol": item["symbol"],
                "band": band,
                "score": score,
                "revenueTrend": trend,
                "interpretation": (
                    f"YoY growth score {score:.1f}/10 ({band}); revenue growth "
                    f"{(trend or 'unknown').lower()}; scored on {item.get('limit')} quarters to "
                    f"{item.get('date')}."
                    if score is not None
                    else "Not enough data to score growth."
                ),
                "latestQuarterDate": item.get("date"),
                "quartersScored": item.get("limit"),
            }
        )
    bands: dict[str, str] = {}
    for floor, value, label in GROWTH_BANDS:
        bands[str(value)] = (
            f"{label} (YoY growth ≥ {floor * 100:.0f}%)"
            if floor != float("-inf")
            else f"{label} (below -10%)"
        )
    definitions = {
        "score": (
            "1–10 weighted score of year-over-year growth in revenue, EPS, operating income, "
            "gross profit, EBITDA, gross margin and net income; recent quarters weigh most."
        ),
        "bands": bands,
        "revenueTrend": (
            f"Accelerating / Decelerating: latest YoY revenue growth is more than "
            f"{ACCEL_THRESHOLD * 100:.0f} pp above / below the prior quarter's (adds / subtracts "
            "1 point); else Steady; Unknown if there is too little history."
        ),
    }
    return llm_envelope("earningsGrowth", records, definitions, standard.get("errors"))


def to_llm_surprise_summary(standard: dict[str, Any]) -> dict[str, Any]:
    records = []
    for item in standard.get("surpriseSummary", []):
        evaluated = item.get("quartersEvaluated") or 0
        eps_beats, rev_beats = item.get("consecutiveEpsBeats"), item.get("consecutiveRevenueBeats")
        capped = item.get("epsBeatStreakCapped") or item.get("revenueBeatStreakCapped")
        latest_eps, latest_rev = (
            num(item.get("latestEpsSurprisePct")),
            num(item.get("latestRevenueSurprisePct")),
        )
        avg_eps, avg_rev = (
            num(item.get("averageEpsSurprisePct")),
            num(item.get("averageRevenueSurprisePct")),
        )
        records.append(
            {
                "symbol": item["symbol"],
                "interpretation": (
                    f"Beat EPS the last {eps_beats} and revenue the last {rev_beats} of "
                    f"{evaluated} quarters{' (streak runs the whole window)' if capped else ''}; "
                    f"latest surprise EPS {signed_pct(latest_eps)}, revenue {signed_pct(latest_rev)}; "
                    f"average EPS {signed_pct(avg_eps)}, revenue {signed_pct(avg_rev)}."
                ),
                "latestReportDate": item.get("asOfDate"),
                "quartersEvaluated": evaluated,
                "latestEpsSurprisePct": latest_eps,
                "latestRevenueSurprisePct": latest_rev,
                "averageEpsSurprisePct": avg_eps,
                "averageRevenueSurprisePct": avg_rev,
                "consecutiveEpsBeats": eps_beats,
                "epsStreakCapped": item.get("epsBeatStreakCapped"),
                "consecutiveRevenueBeats": rev_beats,
                "revenueStreakCapped": item.get("revenueBeatStreakCapped"),
            }
        )
    definitions = {
        "surprisePct": "(actual − estimate) ÷ |estimate| × 100.",
        "consecutiveBeats": "Most recent quarters in a row that beat the estimate.",
        "streakCapped": "True when the streak covers every evaluated quarter (it may be longer).",
    }
    return llm_envelope("surpriseSummary", records, definitions, standard.get("errors"))


def to_llm_actual_vs_estimates(standard: dict[str, Any]) -> dict[str, Any]:
    records = []
    for item in standard.get("actualVsEstimates", []):
        rows = []
        for quarter in item.get("quarters", []):
            rev_actual, rev_est = (
                num(quarter.get("revenueActual")),
                num(quarter.get("revenueEstimated")),
            )
            rows.append(
                {
                    "date": quarter.get("date"),
                    "overallStatus": quarter.get("overallStatus"),
                    "epsActual": num(quarter.get("epsActual")),
                    "epsEstimated": num(quarter.get("epsEstimated")),
                    "epsSurprisePct": ratio_pct(quarter.get("epsSurprise")),
                    "revenueActualB": None if rev_actual is None else round(rev_actual / 1e9, 2),
                    "revenueEstimatedB": None if rev_est is None else round(rev_est / 1e9, 2),
                    "revenueSurprisePct": ratio_pct(quarter.get("revenueSurprise")),
                }
            )
        quarters = item.get("quarters", [])
        eps_beats = sum(1 for q in quarters if q.get("epsStatus") == "beat")
        rev_beats = sum(1 for q in quarters if q.get("revenueStatus") == "beat")
        beats = f"EPS {eps_beats} of {len(quarters)}, revenue {rev_beats} of {len(quarters)}"
        latest = rows[0] if rows else None
        records.append(
            {
                "symbol": item["symbol"],
                "beats": beats,
                "interpretation": (
                    f"Beat {beats} quarters; latest ({latest['date']}) EPS "
                    f"{signed_pct(latest['epsSurprisePct'])} and revenue "
                    f"{signed_pct(latest['revenueSurprisePct'])} vs estimates "
                    f"({latest['overallStatus']})."
                    if latest
                    else "No reported quarters."
                ),
                "quarters": rows,
            }
        )
    definitions = {
        "surprisePct": "(actual − estimate) ÷ |estimate| × 100.",
        "revenueActualB": "Revenue in billions of the reporting currency.",
        "overallStatus": "doubleBeat, doubleMiss, or a mix of EPS and revenue beat/miss/inline.",
    }
    return llm_envelope("actualVsEstimates", records, definitions, standard.get("errors"))
