"""LLM view of sector summary results (single- and multi-period).

Run: uv run pytest tests/sdk/test_sector_summary_views.py --no-cov -q
"""

from typing import Any

from mi_sdk.domain.response_view import ResponseView
from mi_sdk.views.sector_summary import render, to_llm


def period(code: str, ret: float, excess: float, rank: int) -> dict[str, Any]:
    return {
        "periodCode": code,
        "performance": {"absoluteChange": 1.0, "returnPct": ret},
        "relativeStrength": {"excessReturnPct": excess, "outperformedBenchmark": excess > 0},
        "ranking": {"returnRank": rank, "relativeStrengthRank": rank},
    }


def multi() -> dict[str, Any]:
    return {
        "provider": "FMP",
        "status": "partial",
        "asOfDate": "2026-12-21",
        "benchmark": {
            "symbol": "SPY",
            "periods": [
                {"periodCode": "2W", "performance": {"returnPct": 1.5}},
                {"periodCode": "1M", "performance": {"returnPct": 2.5}},
            ],
        },
        "requestedSectorCount": 3,
        "successfulSectorCount": 2,
        "failedSectorCount": 1,
        "sectors": [
            {
                "symbol": "XLK",
                "sectorCode": "TECHNOLOGY",
                "sectorName": "Technology",
                "periods": [period("2W", 7.0, 5.5, 1), period("1M", 1.0, -1.5, 2)],
            },
            {
                "symbol": "XLB",
                "sectorCode": "MATERIALS",
                "sectorName": "Materials",
                "periods": [period("2W", -5.0, -6.5, 2), period("1M", 4.0, 1.5, 1)],
            },
        ],
        "errors": [{"symbol": "XLE", "code": "PROVIDER_ERROR", "message": "failed", "x": 1}],
    }


def single() -> dict[str, Any]:
    return {
        "provider": "FMP",
        "status": "success",
        "asOfDate": "2026-12-21",
        "period": {"periodCode": "1M", "requestedTradingDays": 21},
        "benchmark": {"symbol": "SPY", "currentAdjustedClose": 731.48, "returnPct": 2.5142},
        "sectors": [
            {
                "symbol": "XLC",
                "sectorName": "Communication Services",
                "current": {"date": "2026-12-21", "adjustedClose": 115.23},
                "lookback": {"date": "2026-11-19", "adjustedClose": 102.43},
                "performance": {"absoluteChange": 12.8, "returnPct": 12.4963},
                "relativeStrength": {"excessReturnPct": 9.9821, "outperformedBenchmark": True},
                "ranking": {"returnRank": 1, "relativeStrengthRank": 1},
            }
        ],
        "errors": [],
    }


def test_multi_period_llm_view() -> None:
    view = to_llm(multi(), sort_by="relative_strength", sort_direction="desc")
    assert view["view"] == "llm" and view["sectorCount"] == 2
    assert view["benchmark"] == {"symbol": "SPY", "returnPctByPeriod": {"2W": 1.5, "1M": 2.5}}
    assert view["sortedBy"] == "relative strength, 2W, desc"
    assert view["highlights"] == {
        "period": "2W",
        "leader": {"symbol": "XLK", "excessReturnPct": 5.5},
        "laggard": {"symbol": "XLB", "excessReturnPct": -6.5},
        "beatBenchmark": "1 of 2",
    }
    xlk = view["sectors"][0]
    assert xlk["outperformedIn"] == "1 of 2 periods"
    assert xlk["interpretation"] == (
        "XLK beat SPY in 1 of 2 periods; excess return 2W +5.50 pp (rank 1 of 2), "
        "1M -1.50 pp (rank 2 of 2)."
    )
    assert xlk["periods"][0] == {
        "period": "2W",
        "returnPct": 7.0,
        "excessReturnPct": 5.5,
        "relativeStrengthRank": "1 of 2",
        "outperformed": True,
    }
    assert view["errors"] == [{"symbol": "XLE", "message": "failed"}]
    text = str(view)
    assert "provider" not in text and "adjustedClose" not in text and "sectorCode" not in text


def test_single_period_maps_to_same_shape() -> None:
    view = to_llm(single())
    assert view["benchmark"]["returnPctByPeriod"] == {"1M": 2.5142}
    (record,) = view["sectors"]
    assert set(record) == set(to_llm(multi())["sectors"][0])
    assert record["outperformedIn"] == "1 of 1 period"
    assert record["periods"][0]["relativeStrengthRank"] == "1 of 1"
    assert "115.23" not in str(view)


def test_empty_result_and_render() -> None:
    empty = {"asOfDate": "2026-12-21", "benchmark": {"symbol": "SPY"}, "sectors": [], "errors": []}
    view = to_llm(empty)
    assert view["highlights"] is None and view["sortedBy"] is None and view["sectors"] == []
    assert render(multi(), ResponseView.STANDARD) == multi()
    assert render(multi(), ResponseView.LLM)["view"] == "llm"
