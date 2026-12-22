"""LLM view of sector leadership results.

Run: uv run pytest tests/sdk/test_sector_leadership_views.py --no-cov -q
"""

from typing import Any

import pytest

from mi_sdk.domain.response_view import ResponseView
from mi_sdk.views.sector_leadership import STATUS_MEANINGS, render, to_llm


def leader(symbol: str, status: str, ranks: tuple[int, int, int], entry: bool) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "sector": f"{symbol} sector",
        "relativeStrengthRank": ranks[1],
        "returnRank": 1,
        "outperformedBenchmark": True,
        "interpretation": {"status": status, "supports_entry": entry, "reason": "r"},
        "evidence": {
            code: {
                "relativeStrengthRank": rank,
                "rankedCount": 11,
                "excessReturnPct": 4.0 - rank,
                "returnPct": 5.0,
            }
            for code, rank in zip(("2W", "1M", "3M"), ranks, strict=True)
        },
    }


def result() -> dict[str, Any]:
    return {
        "benchmark": "SPY",
        "asOfDate": "2026-12-21",
        "requestedSectorCount": 11,
        "successfulSectorCount": 11,
        "failedSectorCount": 0,
        "topN": 3,
        "rankedSectorCount": 11,
        "sectors": [
            leader("XLC", "emerging_leader", (2, 1, 6), True),
            leader("XLK", "strong_established_leader", (1, 2, 3), True),
            leader("XLI", "leader_losing_momentum", (7, 3, 2), False),
        ],
        "errors": [{"symbol": "XLE", "code": "INCOMPLETE_PERIOD_DATA", "message": "Missing 3M"}],
    }


def test_llm_leadership_view() -> None:
    view = to_llm(result())
    assert view["view"] == "llm" and view["topN"] == 3 and view["rankedSectorCount"] == 11
    assert view["entryCandidates"] == ["XLC", "XLK"]
    assert set(view["definitions"]["statuses"]) == set(STATUS_MEANINGS)
    first = view["leaders"][0]
    assert first == {
        "rank": 1,
        "symbol": "XLC",
        "sector": "XLC sector",
        "status": "emerging_leader",
        "supportsEntry": True,
        "interpretation": (
            "Ranks 2W/1M/3M 2, 1, 6 of 11 against a top-3 cutoff, so leadership is new and "
            "building; supports entry. 1M excess return +3.00 pp."
        ),
        "ranks": {"2W": "2 of 11", "1M": "1 of 11", "3M": "6 of 11"},
        "excessReturnPct": {"2W": 2.0, "1M": 3.0, "3M": -2.0},
        "outperformedBenchmark": True,
    }
    assert "no entry signal" in view["leaders"][2]["interpretation"]
    assert view["errors"] == [{"symbol": "XLE", "message": "Missing 3M"}]
    assert all("definitions" not in item for item in view["leaders"])


@pytest.mark.parametrize("status", list(STATUS_MEANINGS))
def test_every_status_reads_as_a_clause(status: str) -> None:
    data = result()
    data["sectors"] = [leader("XLK", status, (1, 2, 3), False)]
    text = to_llm(data)["leaders"][0]["interpretation"]
    clause = STATUS_MEANINGS[status].split(": ", 1)[1].rstrip(".")
    assert f", so {clause};" in text


def test_missing_evidence_degrades_to_null() -> None:
    data = result()
    del data["sectors"][0]["evidence"]
    record = to_llm(data)["leaders"][0]
    assert record["ranks"] == {"2W": None, "1M": None, "3M": None}
    assert "n/a" in record["interpretation"]
    assert render(result(), ResponseView.STANDARD) == result()
