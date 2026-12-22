"""LLM view of SectorSummaryService.build_sector_summary results.

The standard view is the service payload unchanged (validated by the API's
SectorSummaryResponse). The LLM view leads with what matters for sector
allocation (who beats SPY, by how much, and how consistently) and keeps the
returns and ranks that support each conclusion. Single- and multi-period
results map to the same shape.
"""

from __future__ import annotations

from typing import Any

from ..domain.response_view import ResponseView

_SORT_NAMES = {"relative_strength": "relative strength", "performance": "return"}


def _sector_periods(sector: dict[str, Any], single_code: str | None) -> list[dict[str, Any]]:
    if sector.get("periods") is not None:
        return list(sector["periods"])
    if single_code is None or sector.get("relativeStrength") is None:
        return []
    return [
        {
            "periodCode": single_code,
            "performance": sector.get("performance") or {},
            "relativeStrength": sector["relativeStrength"],
            "ranking": sector.get("ranking") or {},
        }
    ]


def _benchmark_returns(result: dict[str, Any], single_code: str | None) -> dict[str, Any]:
    benchmark = result.get("benchmark") or {}
    if benchmark.get("periods") is not None:
        return {
            item["periodCode"]: (item.get("performance") or {}).get("returnPct")
            for item in benchmark["periods"]
        }
    return {single_code: benchmark.get("returnPct")} if single_code else {}


def _periods(count: int) -> str:
    return f"{count} period" if count == 1 else f"{count} periods"


def _pp(value: float | None) -> str:
    return "n/a" if value is None else f"{value:+.2f} pp"


def to_llm(
    result: dict[str, Any],
    *,
    sort_by: str = "relative_strength",
    sort_direction: str = "desc",
) -> dict[str, Any]:
    """Analysis-first sector comparison vs SPY with returns and ranks as evidence."""
    single_code = (result.get("period") or {}).get("periodCode")
    sectors = result.get("sectors", [])
    per_sector = [(sector, _sector_periods(sector, single_code)) for sector in sectors]
    period_order: list[str] = []
    for _, periods in per_sector:
        for item in periods:
            if item["periodCode"] not in period_order:
                period_order.append(item["periodCode"])
    ranked_count = {
        code: sum(1 for _, periods in per_sector if any(p["periodCode"] == code for p in periods))
        for code in period_order
    }

    records = []
    for sector, periods in per_sector:
        rows = []
        for item in periods:
            strength = item["relativeStrength"]
            rank = (item.get("ranking") or {}).get("relativeStrengthRank")
            code = item["periodCode"]
            rows.append(
                {
                    "period": code,
                    "returnPct": (item.get("performance") or {}).get("returnPct"),
                    "excessReturnPct": strength.get("excessReturnPct"),
                    "relativeStrengthRank": None
                    if rank is None
                    else f"{rank} of {ranked_count[code]}",
                    "outperformed": strength.get("outperformedBenchmark"),
                }
            )
        beat = sum(1 for row in rows if row["outperformed"])
        evidence = ", ".join(
            f"{row['period']} {_pp(row['excessReturnPct'])} (rank {row['relativeStrengthRank']})"
            for row in rows
        )
        records.append(
            {
                "symbol": sector["symbol"],
                "sector": sector.get("sectorName"),
                "outperformedIn": f"{beat} of {_periods(len(rows))}",
                "interpretation": (
                    f"{sector['symbol']} beat SPY in {beat} of {_periods(len(rows))}; "
                    f"excess return {evidence}."
                ),
                "periods": rows,
            }
        )

    highlights: dict[str, Any] = {}
    if period_order:
        first = period_order[0]
        scored = [
            (row["excessReturnPct"], record["symbol"])
            for record in records
            for row in record["periods"]
            if row["period"] == first and row["excessReturnPct"] is not None
        ]
        if scored:
            leader, laggard = max(scored), min(scored)
            highlights = {
                "period": first,
                "leader": {"symbol": leader[1], "excessReturnPct": leader[0]},
                "laggard": {"symbol": laggard[1], "excessReturnPct": laggard[0]},
                "beatBenchmark": f"{sum(1 for value, _ in scored if value > 0)} of {len(scored)}",
            }

    sort_period = period_order[0] if period_order else None
    return {
        "view": ResponseView.LLM.value,
        "asOfDate": result.get("asOfDate"),
        "benchmark": {
            "symbol": (result.get("benchmark") or {}).get("symbol", "SPY"),
            "returnPctByPeriod": _benchmark_returns(result, single_code),
        },
        "sortedBy": (
            f"{_SORT_NAMES.get(sort_by, sort_by)}, {sort_period}, {sort_direction}"
            if sort_period
            else None
        ),
        "sectorCount": len(records),
        "highlights": highlights or None,
        "definitions": definitions(),
        "sectors": records,
        "errors": [
            {"symbol": error.get("symbol"), "message": error.get("message")}
            for error in result.get("errors", [])
        ],
    }


def definitions() -> dict[str, str]:
    """Metric meanings, sent once per LLM response."""
    return {
        "returnPct": "Sector ETF dividend-adjusted price return over the period, in %.",
        "excessReturnPct": (
            "Sector return minus SPY return over the same sessions, in percentage points; "
            "positive = outperformed SPY."
        ),
        "relativeStrengthRank": (
            "Rank by excessReturnPct among sectors with data for that period (1 = strongest)."
        ),
        "periods": "1D = one trading session; YTD currently = last 252 sessions (same as 1Y).",
        "highlights": "Leader, laggard and the count beating SPY for the first requested period.",
    }


def render(result: dict[str, Any], view: ResponseView, **sort: str) -> dict[str, Any]:
    """Standard = the service payload unchanged; LLM = to_llm."""
    return to_llm(result, **sort) if view is ResponseView.LLM else result
