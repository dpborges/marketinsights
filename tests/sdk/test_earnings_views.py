"""LLM views of earnings responses.

Run: uv run pytest tests/sdk/test_earnings_views.py --no-cov -q
"""

import pytest

from mi_sdk.views.earnings import (
    growth_key,
    to_llm_actual_vs_estimates,
    to_llm_quarterly,
    to_llm_surprise_summary,
    to_llm_yoy_score,
)


@pytest.mark.parametrize(
    ("field", "key"),
    [
        ("growthRevenue", "revenueGrowthPct"),
        ("growthEPSDiluted", "epsDilutedGrowthPct"),
        ("growthEBITDA", "ebitdaGrowthPct"),
        ("growthGrossProfitRatio", "grossProfitRatioGrowthPct"),
        ("growthWeightedAverageShsOutDil", "weightedAverageShsOutDilGrowthPct"),
    ],
)
def test_growth_key(field: str, key: str) -> None:
    assert growth_key(field) == key


def quarter(date: str, period: str, revenue: str, eps: str) -> dict[str, str]:
    return {
        "symbol": "NVDA",
        "date": date,
        "fiscalYear": "2027",
        "period": period,
        "reportedCurrency": "USD",
        "growthRevenue": revenue,
        "growthEPSDiluted": eps,
    }


def test_quarterly() -> None:
    standard = {
        "earnings": [
            {
                "symbol": "NVDA",
                "period": "quarter",
                "limit": 3,
                "quarters": [
                    quarter("2026-04-26", "Q1", "0.1980", "0.3580"),
                    quarter("2026-10-25", "Q3", "0.2039", "0.0976"),
                    quarter("2026-07-26", "Q2", "0.1790", "0.0293"),
                ],
            }
        ],
        "errors": [],
        "summary": {"requested": 1, "successful": 1, "failed": 0},
    }
    record = to_llm_quarterly(standard)["earnings"][0]
    assert [q["fiscalPeriod"] for q in record["quarters"]] == [
        "Q3 FY2027",
        "Q2 FY2027",
        "Q1 FY2027",
    ]
    assert record["quarters"][0] == {
        "fiscalPeriod": "Q3 FY2027",
        "date": "2026-10-25",
        "revenueGrowthPct": 20.39,
        "epsDilutedGrowthPct": 9.76,
    }
    assert record["interpretation"] == (
        "Q3 FY2027: revenue +20.39% QoQ; diluted EPS +9.76%; revenue growth accelerating vs "
        "the prior 2-quarter average of +18.85%."
    )


def test_quarterly_definitions_say_quarter_over_quarter() -> None:
    definitions = to_llm_quarterly({"earnings": [], "errors": []})["definitions"]
    assert "Quarter-over-quarter" in definitions["growthPct"]


def test_yoy_score() -> None:
    view = to_llm_yoy_score(
        {
            "earningsGrowth": [
                {
                    "symbol": "NVDA",
                    "date": "2026-10-25",
                    "yoyGrowthScore": "Hypergrowth",
                    "yoyGrowthScoreValue": 9.7,
                    "revenueTrend": "Steady",
                    "limit": 8,
                }
            ],
            "errors": [],
        }
    )
    record = view["earningsGrowth"][0]
    assert record["interpretation"] == (
        "YoY growth score 9.7/10 (Hypergrowth); revenue growth steady; scored on 8 quarters to "
        "2026-10-25."
    )
    assert view["definitions"]["bands"]["10"] == "Hypergrowth (YoY growth ≥ 40%)"
    assert view["definitions"]["bands"]["1"] == "Contracting (below -10%)"


def test_surprise_summary() -> None:
    record = to_llm_surprise_summary(
        {
            "surpriseSummary": [
                {
                    "symbol": "NVDA",
                    "limit": 12,
                    "quartersEvaluated": 12,
                    "asOfDate": "2026-11-17",
                    "latestEpsSurprisePct": "7.63",
                    "latestRevenueSurprisePct": "6.01",
                    "averageEpsSurprisePct": "7.01",
                    "averageRevenueSurprisePct": "4.27",
                    "consecutiveEpsBeats": 12,
                    "epsBeatStreakCapped": True,
                    "consecutiveRevenueBeats": 12,
                    "revenueBeatStreakCapped": True,
                }
            ],
            "errors": [],
        }
    )["surpriseSummary"][0]
    assert record["latestEpsSurprisePct"] == 7.63
    assert record["interpretation"].startswith(
        "Beat EPS the last 12 and revenue the last 12 of 12 quarters (streak runs the whole window)"
    )


def test_actual_vs_estimates() -> None:
    record = to_llm_actual_vs_estimates(
        {
            "actualVsEstimates": [
                {
                    "symbol": "NVDA",
                    "period": "quarter",
                    "limit": 2,
                    "quarters": [
                        {
                            "date": "2026-11-17",
                            "epsActual": "2.68",
                            "epsEstimated": "2.49",
                            "epsDiff": "0.19",
                            "epsSurprise": "0.0763",
                            "epsStatus": "beat",
                            "revenueActual": "115844000000",
                            "revenueEstimated": "109280400000",
                            "revenueDiff": "6563600000",
                            "revenueSurprise": "0.0601",
                            "revenueStatus": "beat",
                            "overallStatus": "doubleBeat",
                            "lastUpdated": "2026-12-21",
                        },
                        {
                            "date": "2026-08-26",
                            "epsActual": "2.00",
                            "epsEstimated": "2.09",
                            "epsSurprise": "-0.0431",
                            "epsStatus": "miss",
                            "revenueActual": None,
                            "revenueEstimated": "92212870000",
                            "revenueSurprise": None,
                            "revenueStatus": None,
                            "overallStatus": "epsMiss",
                        },
                    ],
                }
            ],
            "errors": [],
        }
    )["actualVsEstimates"][0]
    assert record["beats"] == "EPS 1 of 2, revenue 1 of 2"
    assert record["quarters"][0]["revenueActualB"] == 115.84
    assert record["quarters"][0]["epsSurprisePct"] == 7.63
    assert record["quarters"][1]["revenueActualB"] is None
    assert "lastUpdated" not in str(record) and "epsDiff" not in str(record)
