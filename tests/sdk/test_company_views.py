"""LLM views of company responses.

Run: uv run pytest tests/sdk/test_company_views.py --no-cov -q
"""

from mi_sdk.views.company import to_llm_price_quote, to_llm_profile, to_llm_summary

PROFILE = {
    "symbol": "NVDA",
    "companyName": "NVIDIA Corporation",
    "price": 141.44,
    "marketCap": 3394560000000,
    "beta": 2.317,
    "lastDividend": 0.76,
    "range": "118.25-243.37",
    "changePercentage": 0.15579,
    "volume": 234550756,
    "averageVolume": 195713294,
    "currency": "USD",
    "cik": "0001045810",
    "isin": "US67066G1040",
    "cusip": "67066G104",
    "exchange": "NASDAQ",
    "industry": "Semiconductors",
    "website": "https://www.nvidia.com",
    "description": "NVIDIA makes GPUs. It also sells networking. It was founded in 1993.",
    "ceo": "Jensen Huang",
    "sector": "Technology",
    "country": "US",
    "fullTimeEmployees": "42000",
    "phone": "408 486 2000",
    "image": "https://x/NVDA.png",
    "ipoDate": "1999-01-22",
    "isEtf": False,
}


def test_profile() -> None:
    view = to_llm_profile({"companies": [PROFILE], "errors": []})
    record = view["companies"][0]
    assert record["businessSummary"] == "NVIDIA makes GPUs. It also sells networking."
    assert (record["rangeLow"], record["rangeHigh"], record["rangePositionPct"]) == (
        118.25,
        243.37,
        18.5,
    )
    assert record["relativeVolume"] == 1.2 and record["dividendYieldPct"] == 0.54
    assert record["fullTimeEmployees"] == 42000 and record["marketCap"] == 3394560000000
    assert record["interpretation"].startswith("NVIDIA Corporation: mega-cap (3.4T); beta 2.32;")
    text = str(view)
    for dropped in ("cik", "isin", "cusip", "website", "phone", "image", "0001045810"):
        assert dropped not in text


def test_profile_missing_values_stay_null() -> None:
    record = to_llm_profile(
        {
            "companies": [{"symbol": "X", "range": "", "price": None, "lastDividend": 0}],
            "errors": [],
        }
    )["companies"][0]
    assert record["rangePositionPct"] is None and record["dividendYieldPct"] is None
    assert record["businessSummary"] is None


def test_summary_and_quote() -> None:
    summary = to_llm_summary(
        {
            "companies": [
                {
                    "symbol": "NVDA",
                    "name": "NVIDIA Corporation",
                    "price": 141.44,
                    "sector": "Technology",
                    "industry": "Semiconductors",
                }
            ],
            "errors": [],
        }
    )
    assert summary["companies"][0]["interpretation"] == (
        "NVIDIA Corporation (Technology / Semiconductors), $141.44."
    )
    quote = to_llm_price_quote(
        {
            "quotes": [
                {"symbol": "NVDA", "price": "141.44", "change": "0.22", "volume": 234550756}
            ],
            "errors": [],
        }
    )["quotes"][0]
    assert quote["changePct"] == 0.16
    assert quote["interpretation"] == "$141.44, +0.16% on the day (+0.22), volume 234.6M."
