"""EarningsService: field groups, limits, periods, scoring, batch errors (adapter mocked)."""

from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import pytest

from mi_sdk.interfaces.adapters import EarningsAdapter
from mi_sdk.providers.common.exceptions import ProviderError
from mi_sdk.services.earnings_service import (
    ANCHOR_FIELDS,
    GROWTH_FIELD_GROUPS,
    EarningsService,
)
from mi_sdk.services.exceptions import MarketDataError

ALL_GROWTH_FIELDS = {field for fields in GROWTH_FIELD_GROUPS.values() for field in fields}


def provider_rows(symbol: str, count: int, growth: float = 0.025) -> list[dict[str, Any]]:
    """FMP-like rows, oldest first (the service sorts newest first)."""
    rows = []
    for index in range(count):
        quarter = index % 4 + 1
        rows.append(
            {
                "symbol": symbol,
                "date": f"{2020 + index // 4}-{quarter * 3:02d}-30",
                "fiscalYear": str(2020 + index // 4),
                "period": f"Q{quarter}",
                "reportedCurrency": "USD",
                **dict.fromkeys(ALL_GROWTH_FIELDS, growth),
                "unlistedField": 1,
            }
        )
    return rows


@pytest.fixture
def adapter() -> AsyncMock:
    mock = AsyncMock(spec=EarningsAdapter)
    mock.get_quarterly_earnings.side_effect = lambda symbol, period, limit: provider_rows(
        symbol, limit
    )
    return mock


# ---------- get_quarterly_earnings_growth ----------
async def test_quarterly_defaults(adapter: AsyncMock) -> None:
    result = await EarningsService(adapter).get_quarterly_earnings_growth(["ibm", "ORCL"])
    assert result["summary"] == {"requested": 2, "successful": 2, "failed": 0}
    assert adapter.get_quarterly_earnings.await_count == 2
    adapter.get_quarterly_earnings.assert_any_await("IBM", "quarter", 4)
    block = result["earnings"][0]
    assert {key: block[key] for key in ("symbol", "period", "limit")} == {
        "symbol": "IBM",
        "period": "quarter",
        "limit": 4,
    }
    assert "rows" not in block
    assert len(block["quarters"]) == 4
    quarter = block["quarters"][0]
    assert list(quarter) == [*ANCHOR_FIELDS, *GROWTH_FIELD_GROUPS["headline"]]
    assert quarter["growthRevenue"] == Decimal("0.0250")
    dates = [quarter["date"] for quarter in block["quarters"]]
    assert dates == sorted(dates, reverse=True)  # newest first


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (-0.0034378277590024473, Decimal("-0.0034")),
        (0.88684119875990, Decimal("0.8868")),
        (0.00005, Decimal("0.0001")),  # half-up
        (-0.00005, Decimal("-0.0001")),
        (0, Decimal("0.0000")),
        (2, Decimal("2.0000")),
        (None, None),
        ("0.1", None),
        (True, None),
        (float("nan"), None),
        (float("inf"), None),
    ],
)
async def test_growth_values_are_decimal_4_places(
    adapter: AsyncMock, raw: Any, expected: Decimal | None
) -> None:
    adapter.get_quarterly_earnings.side_effect = None
    adapter.get_quarterly_earnings.return_value = [
        {"symbol": "IBM", "date": "2026-09-30", "growthRevenue": raw}
    ]
    result = await EarningsService(adapter).get_quarterly_earnings_growth("IBM", limit=1)
    value = result["earnings"][0]["quarters"][0]["growthRevenue"]
    assert value == expected
    if expected is not None:
        assert isinstance(value, Decimal)
        assert value.as_tuple().exponent == -4


async def test_combined_groups_union_without_duplicates(adapter: AsyncMock) -> None:
    result = await EarningsService(adapter).get_quarterly_earnings_growth(
        "IBM", fields="headline, margins_and_costs"
    )
    quarter = result["earnings"][0]["quarters"][0]
    expected = dict.fromkeys(
        [*GROWTH_FIELD_GROUPS["headline"], *GROWTH_FIELD_GROUPS["margins_and_costs"]]
    )
    assert list(quarter) == [*ANCHOR_FIELDS, *expected]


async def test_all_fields(adapter: AsyncMock) -> None:
    result = await EarningsService(adapter).get_quarterly_earnings_growth("IBM", fields="ALL")
    quarter = result["earnings"][0]["quarters"][0]
    assert set(quarter) == {*ANCHOR_FIELDS, *ALL_GROWTH_FIELDS}
    assert "unlistedField" not in quarter


async def test_missing_provider_field_is_null(adapter: AsyncMock) -> None:
    adapter.get_quarterly_earnings.side_effect = None
    adapter.get_quarterly_earnings.return_value = [{"symbol": "IBM", "date": "2026-09-30"}]
    result = await EarningsService(adapter).get_quarterly_earnings_growth("IBM", limit=1)
    quarter = result["earnings"][0]["quarters"][0]
    assert quarter["growthRevenue"] is None
    assert quarter["fiscalYear"] is None


@pytest.mark.parametrize(
    "kwargs",
    [
        {"fields": "unknown"},
        {"fields": ""},
        {"fields": "yoy-growth-score"},
        {"period": "annual"},
        {"period": "FY"},
        {"limit": 0},
        {"limit": 41},
        {"limit": True},
        {"symbols": []},
        {"symbols": [f"S{i}" for i in range(11)]},
    ],
)
async def test_quarterly_invalid_input(adapter: AsyncMock, kwargs: dict[str, Any]) -> None:
    arguments = {"symbols": "IBM", **kwargs}
    with pytest.raises(MarketDataError) as caught:
        await EarningsService(adapter).get_quarterly_earnings_growth(**arguments)
    assert caught.value.error_code == "BAD_REQUEST"
    adapter.get_quarterly_earnings.assert_not_awaited()


async def test_per_symbol_errors(adapter: AsyncMock) -> None:
    def fetch(symbol: str, period: str, limit: int) -> Any:
        if symbol == "NONE":
            return []
        if symbol == "BAD":
            return {"unexpected": True}
        if symbol == "LIMIT":
            raise ProviderError("limited", provider="FMP", error_code="RATE_LIMIT_EXCEEDED")
        return provider_rows(symbol, limit)

    adapter.get_quarterly_earnings.side_effect = fetch
    result = await EarningsService(adapter).get_quarterly_earnings_growth(
        ["IBM", "NONE", "BAD", "LIMIT"]
    )
    assert [block["symbol"] for block in result["earnings"]] == ["IBM"]
    assert {error["symbol"]: error["code"] for error in result["errors"]} == {
        "NONE": "SYMBOL_NOT_FOUND",
        "BAD": "PROVIDER_ERROR",
        "LIMIT": "RATE_LIMIT_EXCEEDED",
    }


async def test_all_unavailable_raises(adapter: AsyncMock) -> None:
    adapter.get_quarterly_earnings.side_effect = ProviderError(
        "down", provider="FMP", error_code="PROVIDER_UNAVAILABLE", retryable=True
    )
    with pytest.raises(MarketDataError) as caught:
        await EarningsService(adapter).get_quarterly_earnings_growth(["IBM", "ORCL"])
    assert caught.value.error_code == "PROVIDER_UNAVAILABLE"


def test_field_groups() -> None:
    groups = EarningsService.field_groups()
    assert groups["anchorFields"] == list(ANCHOR_FIELDS)
    assert groups["fieldGroups"] == {
        name: list(fields) for name, fields in GROWTH_FIELD_GROUPS.items()
    }


# ---------- get_yoy_growth_score ----------
async def test_score_defaults(adapter: AsyncMock) -> None:
    result = await EarningsService(adapter).get_yoy_growth_score(["IBM", "ORCL"])
    adapter.get_quarterly_earnings.assert_any_await("IBM", "quarter", 8)
    assert list(result) == ["earningsGrowth", "errors", "summary"]
    assert result["earningsGrowth"][0] == {
        "symbol": "IBM",
        "date": "2021-12-30",  # newest of the 8 provider rows
        "yoyGrowthScore": "Double-digit",
        "yoyGrowthScoreValue": 7.3,
        "revenueTrend": "Steady",
        "limit": 8,
    }


@pytest.mark.parametrize("limit", [8, 12, 40])
async def test_score_uses_exactly_the_limit(adapter: AsyncMock, limit: int) -> None:
    result = await EarningsService(adapter).get_yoy_growth_score("IBM", limit=limit)
    adapter.get_quarterly_earnings.assert_awaited_once_with("IBM", "quarter", limit)
    assert result["earningsGrowth"][0]["limit"] == limit


async def test_score_unavailable_with_too_few_quarters(adapter: AsyncMock) -> None:
    adapter.get_quarterly_earnings.side_effect = lambda symbol, period, limit: provider_rows(
        symbol, 3
    )
    record = (await EarningsService(adapter).get_yoy_growth_score("IBM"))["earningsGrowth"][0]
    assert (record["yoyGrowthScore"], record["yoyGrowthScoreValue"], record["revenueTrend"]) == (
        None,
        None,
        "Unknown",
    )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"period": "annual"},
        {"fields": "headline"},
        {"fields": "all"},
        {"limit": 7},
        {"limit": 4},
        {"limit": 41},
        {"limit": "8"},
    ],
)
async def test_score_invalid_input(adapter: AsyncMock, kwargs: dict[str, Any]) -> None:
    with pytest.raises(MarketDataError) as caught:
        await EarningsService(adapter).get_yoy_growth_score("IBM", **kwargs)
    assert caught.value.error_code == "BAD_REQUEST"
    adapter.get_quarterly_earnings.assert_not_awaited()


# ---------- get_actual_vs_estimates ----------
def report_rows(symbol: str) -> list[dict[str, Any]]:
    """FMP-like /earnings rows, unsorted: 2 scheduled (no actuals) and 6 reported."""
    scheduled = [
        {
            "symbol": symbol,
            "date": day,
            "epsActual": None,
            "epsEstimated": 1.5,
            "revenueActual": None,
            "revenueEstimated": 6.0e10,
            "lastUpdated": "2026-12-18",
        }
        for day in ("2027-05-27", "2027-02-25")
    ]
    reported = [
        {
            "symbol": symbol,
            "date": f"2026-{month:02d}-15",
            "epsActual": 1.1,
            "epsEstimated": 1.0,
            "revenueActual": 90,
            "revenueEstimated": 100,
            "lastUpdated": None,
        }
        for month in (1, 3, 5, 7, 9, 11)
    ]
    return [*reported, *scheduled]


@pytest.fixture
def estimates_adapter() -> AsyncMock:
    mock = AsyncMock(spec=EarningsAdapter)
    mock.get_earnings_reports.side_effect = lambda symbol, limit: report_rows(symbol)
    return mock


async def test_actual_vs_estimates_defaults(estimates_adapter: AsyncMock) -> None:
    result = await EarningsService(estimates_adapter).get_actual_vs_estimates(["nvda", "IBM"])
    assert list(result) == ["actualVsEstimates", "errors", "summary"]
    assert result["summary"] == {"requested": 2, "successful": 2, "failed": 0}
    estimates_adapter.get_earnings_reports.assert_any_await("NVDA", 50)
    block = result["actualVsEstimates"][0]
    assert (block["symbol"], block["period"], block["limit"]) == ("NVDA", "quarter", 4)
    # Newest reported quarters only; scheduled rows without actuals are skipped.
    assert [q["date"] for q in block["quarters"]] == [
        "2026-11-15",
        "2026-09-15",
        "2026-07-15",
        "2026-05-15",
    ]
    quarter = block["quarters"][0]
    assert (quarter["epsStatus"], quarter["revenueStatus"]) == ("beat", "miss")
    assert quarter["epsSurprise"] == Decimal("0.1000")
    assert quarter["revenueSurprise"] == Decimal("-0.1000")
    assert quarter["overallStatus"] == "split"


async def test_actual_vs_estimates_limit(estimates_adapter: AsyncMock) -> None:
    service = EarningsService(estimates_adapter)
    two = await service.get_actual_vs_estimates("NVDA", limit=2)
    assert [q["date"] for q in two["actualVsEstimates"][0]["quarters"]] == [
        "2026-11-15",
        "2026-09-15",
    ]
    many = await service.get_actual_vs_estimates("NVDA", limit=40)
    assert len(many["actualVsEstimates"][0]["quarters"]) == 6  # only what was reported
    estimates_adapter.get_earnings_reports.assert_awaited_with("NVDA", 50)


@pytest.mark.parametrize(
    ("period", "limit"),
    [
        ("upcoming", 4),
        ("annual", 4),
        (None, 4),
        ("quarter", 0),
        ("quarter", 41),
        ("quarter", True),
        ("quarter", None),
    ],
)
async def test_actual_vs_estimates_invalid_query(
    estimates_adapter: AsyncMock, period: object, limit: object
) -> None:
    with pytest.raises(MarketDataError) as caught:
        await EarningsService(estimates_adapter).get_actual_vs_estimates(
            "NVDA",
            period=period,  # type: ignore[arg-type]
            limit=limit,  # type: ignore[arg-type]
        )
    assert caught.value.error_code == "BAD_REQUEST"
    estimates_adapter.get_earnings_reports.assert_not_awaited()


async def test_actual_vs_estimates_empty_payload_is_item_error(
    estimates_adapter: AsyncMock,
) -> None:
    estimates_adapter.get_earnings_reports.side_effect = lambda symbol, limit: (
        [] if symbol == "NONE" else report_rows(symbol)
    )
    result = await EarningsService(estimates_adapter).get_actual_vs_estimates(["NVDA", "NONE"])
    assert result["summary"] == {"requested": 2, "successful": 1, "failed": 1}
    assert [(e["symbol"], e["code"]) for e in result["errors"]] == [("NONE", "SYMBOL_NOT_FOUND")]


async def test_actual_vs_estimates_provider_outage_raises(estimates_adapter: AsyncMock) -> None:
    estimates_adapter.get_earnings_reports.side_effect = ProviderError(
        "down", provider="FMP", error_code="PROVIDER_UNAVAILABLE", retryable=True
    )
    with pytest.raises(MarketDataError) as caught:
        await EarningsService(estimates_adapter).get_actual_vs_estimates("NVDA")
    assert caught.value.error_code == "PROVIDER_UNAVAILABLE"


# ---------- get_surprise_summary ----------
async def test_surprise_summary_defaults(estimates_adapter: AsyncMock) -> None:
    result = await EarningsService(estimates_adapter).get_surprise_summary(["nvda", "IBM"])
    assert list(result) == ["surpriseSummary", "errors", "summary"]
    assert result["summary"] == {"requested": 2, "successful": 2, "failed": 0}
    estimates_adapter.get_earnings_reports.assert_any_await("NVDA", 50)
    item = result["surpriseSummary"][0]
    # report_rows: 6 reported quarters (EPS 1.1 vs 1.0, revenue 90 vs 100); scheduled skipped.
    assert item == {
        "symbol": "NVDA",
        "limit": 12,
        "quartersEvaluated": 6,
        "asOfDate": "2026-11-15",
        "latestEpsSurprisePct": Decimal("10.00"),
        "latestRevenueSurprisePct": Decimal("-10.00"),
        "averageEpsSurprisePct": Decimal("10.00"),
        "averageRevenueSurprisePct": Decimal("-10.00"),
        "consecutiveEpsBeats": 6,
        "epsBeatStreakCapped": True,
        "consecutiveRevenueBeats": 0,
        "revenueBeatStreakCapped": False,
    }


async def test_surprise_summary_limit(estimates_adapter: AsyncMock) -> None:
    result = await EarningsService(estimates_adapter).get_surprise_summary("NVDA", limit=2)
    item = result["surpriseSummary"][0]
    assert (item["limit"], item["quartersEvaluated"], item["consecutiveEpsBeats"]) == (2, 2, 2)


@pytest.mark.parametrize("limit", [0, 21, True, "12", None])
async def test_surprise_summary_invalid_limit(estimates_adapter: AsyncMock, limit: object) -> None:
    with pytest.raises(MarketDataError) as caught:
        await EarningsService(estimates_adapter).get_surprise_summary(
            "NVDA",
            limit=limit,  # type: ignore[arg-type]
        )
    assert caught.value.error_code == "BAD_REQUEST"
    estimates_adapter.get_earnings_reports.assert_not_awaited()


async def test_surprise_summary_item_errors(estimates_adapter: AsyncMock) -> None:
    scheduled_only = [row for row in report_rows("NEW") if row["epsActual"] is None]
    estimates_adapter.get_earnings_reports.side_effect = lambda symbol, limit: (
        [] if symbol == "NONE" else scheduled_only if symbol == "NEW" else report_rows(symbol)
    )
    result = await EarningsService(estimates_adapter).get_surprise_summary(["NVDA", "NONE", "NEW"])
    assert result["summary"] == {"requested": 3, "successful": 1, "failed": 2}
    assert [(e["symbol"], e["code"]) for e in result["errors"]] == [
        ("NONE", "SYMBOL_NOT_FOUND"),
        ("NEW", "SYMBOL_NOT_FOUND"),
    ]
    assert "No reported earnings" in result["errors"][1]["message"]


async def test_surprise_summary_provider_outage_raises(estimates_adapter: AsyncMock) -> None:
    estimates_adapter.get_earnings_reports.side_effect = ProviderError(
        "slow", provider="FMP", error_code="PROVIDER_TIMEOUT", retryable=True
    )
    with pytest.raises(MarketDataError) as caught:
        await EarningsService(estimates_adapter).get_surprise_summary(["NVDA", "IBM"])
    assert caught.value.error_code == "PROVIDER_TIMEOUT"
