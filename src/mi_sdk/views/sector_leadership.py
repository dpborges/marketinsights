"""LLM view of SectorLeadershipService.build_sector_leadership results.

The standard view is the service payload as the API already returns it. The LLM
view leads with the entry decision (status, supportsEntry, a one-line reading of
the three ranks) and keeps the per-period ranks and excess returns behind it.
"""

from __future__ import annotations

from typing import Any

from ..domain.response_view import ResponseView
from ..services.sector_leadership_service import LEADERSHIP_PERIODS

ENTRY_STATUSES = ("strong_established_leader", "emerging_leader")
STATUS_MEANINGS: dict[str, str] = {
    "strong_established_leader": "Top N in 2W, 1M and 3M: leadership is established.",
    "emerging_leader": "Top N in 2W and 1M but not 3M: leadership is new and building.",
    "leader_losing_momentum": "Top N in 1M and 3M but not 2W: leadership is losing momentum.",
    "early_rotation_candidate": "Top N in 2W only: rotation into the sector may be starting.",
    "weak_sector": "Not top N in any period: the sector is lagging.",
    "mixed_transitional": "Any other pattern: the leadership signal is mixed.",
}


def _pp(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.2f} pp"


def definitions(top_n: int | None) -> dict[str, Any]:
    cutoff = f"top {top_n}" if top_n else "top N"
    return {
        "periods": (
            "1M is the anchor (leaders are ranked by 1M relative strength); 2W is momentum; "
            "3M is confirmation."
        ),
        "rank": "Rank by excess return vs SPY among sectors with data (1 = strongest).",
        "cutoff": f"A period counts as leading when the sector is in the {cutoff} for it.",
        "excessReturnPct": "Sector return minus SPY return, in percentage points.",
        "statuses": STATUS_MEANINGS,
        "supportsEntry": f"True only for: {', '.join(ENTRY_STATUSES)}.",
    }


def _interpretation(sector: dict[str, Any], top_n: int | None) -> str:
    status = sector["interpretation"]["status"]
    evidence = sector.get("evidence") or {}
    ranks = [evidence.get(period, {}).get("relativeStrengthRank") for period in LEADERSHIP_PERIODS]
    counts = {evidence.get(p, {}).get("rankedCount") for p in LEADERSHIP_PERIODS} - {None}
    of_n = f" of {counts.pop()}" if len(counts) == 1 else ""
    rank_text = ", ".join("n/a" if r is None else str(r) for r in ranks)
    meaning = STATUS_MEANINGS.get(status, status).split(": ", 1)[-1].rstrip(".")
    entry = (
        "supports entry" if sector["interpretation"].get("supports_entry") else "no entry signal"
    )
    cutoff = f"top-{top_n}" if top_n else "top-N"
    return (
        f"Ranks 2W/1M/3M {rank_text}{of_n} against a {cutoff} cutoff, so {meaning}; {entry}. "
        f"1M excess return {_pp(evidence.get('1M', {}).get('excessReturnPct'))}."
    )


def to_llm(result: dict[str, Any]) -> dict[str, Any]:
    """Entry-decision-first leaders with ranks and excess returns as evidence."""
    top_n = result.get("topN")
    leaders = []
    for position, sector in enumerate(result.get("sectors", []), start=1):
        evidence = sector.get("evidence") or {}
        interpretation = sector["interpretation"]
        leaders.append(
            {
                "rank": position,
                "symbol": sector["symbol"],
                "sector": sector.get("sector"),
                "status": interpretation["status"],
                "supportsEntry": interpretation.get("supports_entry"),
                "interpretation": _interpretation(sector, top_n),
                "ranks": {
                    period: (
                        None
                        if evidence.get(period, {}).get("relativeStrengthRank") is None
                        else f"{evidence[period]['relativeStrengthRank']} of "
                        f"{evidence[period]['rankedCount']}"
                    )
                    for period in LEADERSHIP_PERIODS
                },
                "excessReturnPct": {
                    period: evidence.get(period, {}).get("excessReturnPct")
                    for period in LEADERSHIP_PERIODS
                },
                "outperformedBenchmark": sector.get("outperformedBenchmark"),
            }
        )
    return {
        "view": ResponseView.LLM.value,
        "asOfDate": result.get("asOfDate"),
        "benchmark": result.get("benchmark"),
        "topN": top_n,
        "rankedSectorCount": result.get("rankedSectorCount"),
        "entryCandidates": [leader["symbol"] for leader in leaders if leader["supportsEntry"]],
        "definitions": definitions(top_n),
        "leaders": leaders,
        "errors": [
            {"symbol": error.get("symbol"), "message": error.get("message")}
            for error in result.get("errors", [])
        ],
    }


def render(result: dict[str, Any], view: ResponseView) -> dict[str, Any]:
    """Standard = the service payload unchanged; LLM = to_llm."""
    return to_llm(result) if view is ResponseView.LLM else result
