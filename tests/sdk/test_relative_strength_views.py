"""LLM view of relative-strength responses.

Run: uv run pytest tests/sdk/test_relative_strength_views.py --no-cov -q
"""

from mi_sdk.views.relative_strength import to_llm


def test_relative_strength_llm() -> None:
    standard = {
        "asOfDate": "2026-12-21",
        "benchmark": {
            "symbol": "SPY",
            "periods": [
                {"period": "2W", "startPrice": "718.8", "endPrice": "730.99", "returnPct": 1.6959},
                {"period": "1M", "startPrice": "713.54", "endPrice": "731.48", "returnPct": 2.5142},
            ],
        },
        "relativeStrength": [
            {
                "symbol": "NVDA",
                "periods": [
                    {
                        "period": "2W",
                        "status": "ok",
                        "startPrice": "1",
                        "endPrice": "2",
                        "returnPct": 7.4654,
                        "excessReturnPct": 5.7695,
                        "rsRatio": 1.0567,
                        "outperformedBenchmark": True,
                    },
                    {
                        "period": "1M",
                        "status": "ok",
                        "returnPct": -2.9571,
                        "excessReturnPct": -5.4713,
                        "rsRatio": 0.9466,
                        "outperformedBenchmark": False,
                    },
                ],
            },
            {
                "symbol": "NEW",
                "periods": [
                    {"period": "2W", "status": "insufficient_history", "returnPct": None},
                ],
            },
        ],
        "errors": [],
        "summary": {"requested": 2, "successful": 2, "failed": 0},
    }
    view = to_llm(standard)
    assert view["benchmark"] == {"symbol": "SPY", "returnPctByPeriod": {"2W": 1.7, "1M": 2.51}}
    nvda, new = view["relativeStrength"]
    assert nvda["outperformedIn"] == "1 of 2"
    assert (
        nvda["interpretation"]
        == "NVDA beat SPY in 1 of 2 periods; excess return 2W +5.77 pp, 1M -5.47 pp."
    )
    assert nvda["periods"][0] == {
        "period": "2W",
        "returnPct": 7.47,
        "benchmarkReturnPct": 1.7,
        "excessReturnPct": 5.77,
        "rsRatio": 1.0567,
        "outperformed": True,
    }
    assert new["periods"] == [{"period": "2W", "status": "insufficient_history"}]
    assert new["interpretation"].startswith("Not enough history")
    assert "startPrice" not in str(view) and "summary" not in view
