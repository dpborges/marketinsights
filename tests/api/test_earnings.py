"""Earnings routes with the SDK service mocked.

Run: uv run pytest tests/api/test_earnings.py --no-cov -q
"""

from collections.abc import AsyncIterator
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from mi_api.config import APISettings, Environment
from mi_api.dependencies.earnings import get_earnings_service
from mi_api.main import create_app
from mi_sdk.services.earnings_service import ANCHOR_FIELDS, GROWTH_FIELD_GROUPS, EarningsService
from mi_sdk.services.exceptions import MarketDataError

ANCHORS = {
    "date": "2026-09-30",
    "fiscalYear": "2026",
    "period": "Q3",
    "reportedCurrency": "USD",
}


def batch(records: list[dict[str, Any]], key: str = "earnings") -> dict[str, Any]:
    return {
        key: records,
        "errors": [],
        "summary": {"requested": len(records), "successful": len(records), "failed": 0},
    }


@pytest.fixture
def service() -> AsyncMock:
    source = AsyncMock(spec=EarningsService)
    source.get_quarterly_earnings_growth.side_effect = lambda symbols, period, limit, fields: batch(
        [
            {
                "symbol": symbol,
                "period": period,
                "limit": limit,
                "quarters": [
                    {
                        "symbol": symbol,
                        **ANCHORS,
                        "growthRevenue": Decimal("-0.0034"),
                        "growthEPS": None,
                    }
                ]
                * limit,
            }
            for symbol in symbols
        ]
    )
    source.get_yoy_growth_score.side_effect = lambda symbols, limit: batch(
        [
            {
                "symbol": symbol,
                "date": "2026-11-30",
                "yoyGrowthScore": "Strong",
                "yoyGrowthScoreValue": 8.3,
                "revenueTrend": "Accelerating",
                "limit": limit,
            }
            for symbol in symbols
        ],
        key="earningsGrowth",
    )
    source.get_actual_vs_estimates.side_effect = lambda symbols, period, limit: batch(
        [
            {
                "symbol": symbol,
                "period": period,
                "limit": limit,
                "quarters": [ESTIMATE_QUARTER] * limit,
            }
            for symbol in symbols
        ],
        key="actualVsEstimates",
    )
    source.get_surprise_summary.side_effect = lambda symbols, limit: batch(
        [{"symbol": symbol, **SURPRISE_SUMMARY, "limit": limit} for symbol in symbols],
        key="surpriseSummary",
    )
    return source


SURPRISE_SUMMARY = {
    "quartersEvaluated": 12,
    "asOfDate": "2026-11-17",
    "latestEpsSurprisePct": Decimal("7.63"),
    "latestRevenueSurprisePct": Decimal("6.01"),
    "averageEpsSurprisePct": Decimal("5.10"),
    "averageRevenueSurprisePct": None,
    "consecutiveEpsBeats": 12,
    "epsBeatStreakCapped": True,
    "consecutiveRevenueBeats": 9,
    "revenueBeatStreakCapped": False,
}

ESTIMATE_QUARTER = {
    "date": "2026-11-19",
    "epsActual": Decimal("1.30"),
    "epsEstimated": Decimal("1.25"),
    "epsDiff": Decimal("0.05"),
    "epsSurprise": Decimal("0.0400"),
    "epsStatus": "beat",
    "revenueActual": Decimal("57006000000"),
    "revenueEstimated": Decimal("54920000000"),
    "revenueDiff": Decimal("2086000000"),
    "revenueSurprise": Decimal("0.0380"),
    "revenueStatus": "beat",
    "overallStatus": "doubleBeat",
    "lastUpdated": "2026-11-20",
}


@pytest.fixture
def application(service: AsyncMock) -> FastAPI:
    app = create_app(APISettings(app_env=Environment.TEST))
    app.dependency_overrides[get_earnings_service] = lambda: service
    return app


@pytest.fixture
async def client(application: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application, raise_app_exceptions=False),
        base_url="http://testserver",
    ) as api_client:
        yield api_client


async def test_quarterly_defaults(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get("/api/v1/earnings/quarterly", params={"symbols": "ibm,ORCL"})
    assert response.status_code == 200
    service.get_quarterly_earnings_growth.assert_awaited_once_with(
        ["IBM", "ORCL"], period="quarter", limit=4, fields="headline"
    )
    block = response.json()["earnings"][0]
    assert {key: block[key] for key in ("symbol", "period", "limit")} == {
        "symbol": "IBM",
        "period": "quarter",
        "limit": 4,
    }
    assert "rows" not in block
    assert len(block["quarters"]) == 4
    # Decimal growth values are JSON strings, as market-data.md requires.
    assert block["quarters"][0] == {
        "symbol": "IBM",
        **ANCHORS,
        "growthRevenue": "-0.0034",
        "growthEPS": None,
    }


async def test_quarterly_passes_query_and_ignores_period(
    client: httpx.AsyncClient, service: AsyncMock
) -> None:
    params = {
        "symbols": "IBM",
        "period": "annual",
        "limit": "2",
        "fields": "headline, opex_drivers",
    }
    response = await client.get("/api/v1/earnings/quarterly", params=params)
    assert response.status_code == 200
    service.get_quarterly_earnings_growth.assert_awaited_once_with(
        ["IBM"], period="quarter", limit=2, fields="headline,opex_drivers"
    )


async def test_score_defaults(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(
        "/api/v1/earnings/yoy-growth-score",
        params={"symbols": "IBM,ORCL", "period": "annual", "fields": "headline"},
    )
    assert response.status_code == 200
    # period and fields are not API parameters: ignored, SDK defaults apply.
    service.get_yoy_growth_score.assert_awaited_once_with(["IBM", "ORCL"], limit=8)
    payload = response.json()
    assert list(payload) == ["earningsGrowth", "errors", "summary"]
    assert payload["earningsGrowth"][1] == {
        "symbol": "ORCL",
        "date": "2026-11-30",
        "yoyGrowthScore": "Strong",
        "yoyGrowthScoreValue": 8.3,
        "revenueTrend": "Accelerating",
        "limit": 8,
    }


async def test_score_limit(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(
        "/api/v1/earnings/yoy-growth-score", params={"symbols": "IBM", "limit": "12"}
    )
    assert response.status_code == 200
    service.get_yoy_growth_score.assert_awaited_once_with(["IBM"], limit=12)


async def test_field_groups(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get("/api/v1/earnings/field-groups")
    assert response.status_code == 200
    assert response.json() == {
        "anchorFields": list(ANCHOR_FIELDS),
        "fieldGroups": {name: list(fields) for name, fields in GROWTH_FIELD_GROUPS.items()},
    }


@pytest.mark.parametrize(
    ("path", "params", "parameter"),
    [
        ("quarterly", {}, "symbols"),
        ("quarterly", {"symbols": ",".join(f"S{i}" for i in range(11))}, "symbols"),
        ("quarterly", {"limit": "0"}, "limit"),
        ("quarterly", {"limit": "41"}, "limit"),
        ("quarterly", {"limit": "four"}, "limit"),
        ("quarterly", {"fields": "nope"}, "fields"),
        ("quarterly", {"fields": ""}, "fields"),
        ("quarterly", {"fields": "yoy-growth-score"}, "fields"),
        ("yoy-growth-score", {}, "symbols"),
        ("yoy-growth-score", {"limit": "4"}, "limit"),
        ("yoy-growth-score", {"limit": "7"}, "limit"),
        ("yoy-growth-score", {"limit": "41"}, "limit"),
    ],
)
async def test_invalid_query_is_400(
    client: httpx.AsyncClient,
    service: AsyncMock,
    path: str,
    params: dict[str, str],
    parameter: str,
) -> None:
    query = {"symbols": "IBM", **params} if parameter != "symbols" else params
    response = await client.get(f"/api/v1/earnings/{path}", params=query)
    assert response.status_code == 400
    assert response.json()["error"]["parameter"] == parameter
    service.get_quarterly_earnings_growth.assert_not_awaited()
    service.get_yoy_growth_score.assert_not_awaited()


@pytest.mark.parametrize("path", ["quarterly", "yoy-growth-score"])
@pytest.mark.parametrize(
    ("code", "status"), [("PROVIDER_UNAVAILABLE", 503), ("PROVIDER_TIMEOUT", 504)]
)
async def test_operation_errors(
    client: httpx.AsyncClient, service: AsyncMock, path: str, code: str, status: int
) -> None:
    error = MarketDataError("Market data provider is unavailable.", code, retryable=True)
    service.get_quarterly_earnings_growth.side_effect = error
    service.get_yoy_growth_score.side_effect = error
    response = await client.get(f"/api/v1/earnings/{path}", params={"symbols": "IBM"})
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


async def test_routes_in_openapi(client: httpx.AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]
    for path in ("/api/v1/earnings/quarterly", "/api/v1/earnings/yoy-growth-score"):
        assert {"200", "400", "503", "504"} <= set(paths[path]["get"]["responses"])
    params = {
        path: {p["name"] for p in paths[f"/api/v1/earnings/{path}"]["get"].get("parameters", [])}
        for path in ("quarterly", "yoy-growth-score", "field-groups")
    }
    assert params == {
        "quarterly": {"symbols", "limit", "fields", "view"},
        "yoy-growth-score": {"symbols", "limit", "view"},
        "field-groups": set(),
    }
    defaults = {
        path: next(
            p["schema"].get("default")
            for p in paths[f"/api/v1/earnings/{path}"]["get"]["parameters"]
            if p["name"] == "limit"
        )
        for path in ("quarterly", "yoy-growth-score")
    }
    assert defaults == {"quarterly": "4", "yoy-growth-score": "8"}
    fields = next(
        p["schema"].get("default")
        for p in paths["/api/v1/earnings/quarterly"]["get"]["parameters"]
        if p["name"] == "fields"
    )
    assert fields == "headline"


# ---------- /earnings/actual-vs-estimates ----------
ACTUAL_VS_ESTIMATES = "/api/v1/earnings/actual-vs-estimates"


async def test_actual_vs_estimates_defaults(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(ACTUAL_VS_ESTIMATES, params={"symbols": "nvda,IBM"})
    assert response.status_code == 200
    service.get_actual_vs_estimates.assert_awaited_once_with(
        ["NVDA", "IBM"], period="quarter", limit=4
    )
    payload = response.json()
    assert list(payload) == ["actualVsEstimates", "errors", "summary"]
    block = payload["actualVsEstimates"][0]
    assert (block["symbol"], block["period"], block["limit"]) == ("NVDA", "quarter", 4)
    assert len(block["quarters"]) == 4
    # Decimals are JSON strings; keys are camelCase.
    assert block["quarters"][0] == {
        **ESTIMATE_QUARTER,
        "epsActual": "1.30",
        "epsEstimated": "1.25",
        "epsDiff": "0.05",
        "epsSurprise": "0.0400",
        "revenueActual": "57006000000",
        "revenueEstimated": "54920000000",
        "revenueDiff": "2086000000",
        "revenueSurprise": "0.0380",
    }


async def test_actual_vs_estimates_limit_and_ignores_period(
    client: httpx.AsyncClient, service: AsyncMock
) -> None:
    response = await client.get(
        ACTUAL_VS_ESTIMATES,
        params={"symbols": "NVDA,IBM", "period": "upcoming", "limit": "2"},
    )
    assert response.status_code == 200
    # period is not an API parameter: ignored, always quarter.
    service.get_actual_vs_estimates.assert_awaited_once_with(
        ["NVDA", "IBM"], period="quarter", limit=2
    )
    assert len(response.json()["actualVsEstimates"][0]["quarters"]) == 2


@pytest.mark.parametrize("limit", ["0", "41", "two", ""])
async def test_actual_vs_estimates_invalid_limit(
    client: httpx.AsyncClient, service: AsyncMock, limit: str
) -> None:
    response = await client.get(ACTUAL_VS_ESTIMATES, params={"symbols": "NVDA", "limit": limit})
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_QUERY_PARAMETER"
    assert response.json()["error"]["parameter"] == "limit"
    service.get_actual_vs_estimates.assert_not_awaited()


async def test_old_estimates_route_is_gone(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/earnings/estimates", params={"symbols": "NVDA"})
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("code", "status"), [("PROVIDER_UNAVAILABLE", 503), ("PROVIDER_TIMEOUT", 504)]
)
async def test_actual_vs_estimates_operation_errors(
    client: httpx.AsyncClient, service: AsyncMock, code: str, status: int
) -> None:
    service.get_actual_vs_estimates.side_effect = MarketDataError("down", code, retryable=True)
    response = await client.get(ACTUAL_VS_ESTIMATES, params={"symbols": "NVDA"})
    assert response.status_code == status


async def test_actual_vs_estimates_openapi_params(client: httpx.AsyncClient) -> None:
    spec = (await client.get("/openapi.json")).json()
    params = spec["paths"][ACTUAL_VS_ESTIMATES]["get"]["parameters"]
    assert {p["name"]: p["schema"].get("default") for p in params} == {
        "symbols": None,
        "limit": "4",
        "view": "standard",
    }


# ---------- /earnings/surprise-summary ----------
SURPRISE = "/api/v1/earnings/surprise-summary"


async def test_surprise_summary_defaults(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(SURPRISE, params={"symbols": "nvda,IBM"})
    assert response.status_code == 200
    service.get_surprise_summary.assert_awaited_once_with(["NVDA", "IBM"], limit=12)
    payload = response.json()
    assert list(payload) == ["surpriseSummary", "errors", "summary"]
    assert payload["surpriseSummary"][0] == {
        "symbol": "NVDA",
        "limit": 12,
        "quartersEvaluated": 12,
        "asOfDate": "2026-11-17",
        "latestEpsSurprisePct": "7.63",
        "latestRevenueSurprisePct": "6.01",
        "averageEpsSurprisePct": "5.10",
        "averageRevenueSurprisePct": None,
        "consecutiveEpsBeats": 12,
        "epsBeatStreakCapped": True,
        "consecutiveRevenueBeats": 9,
        "revenueBeatStreakCapped": False,
    }


async def test_surprise_summary_limit(client: httpx.AsyncClient, service: AsyncMock) -> None:
    response = await client.get(SURPRISE, params={"symbols": "NVDA", "limit": "20"})
    assert response.status_code == 200
    service.get_surprise_summary.assert_awaited_once_with(["NVDA"], limit=20)


@pytest.mark.parametrize("limit", ["0", "21", "x", ""])
async def test_surprise_summary_invalid_limit(
    client: httpx.AsyncClient, service: AsyncMock, limit: str
) -> None:
    response = await client.get(SURPRISE, params={"symbols": "NVDA", "limit": limit})
    assert response.status_code == 400
    error = response.json()["error"]
    assert (error["code"], error["parameter"]) == ("INVALID_QUERY_PARAMETER", "limit")
    assert "1 to 20" in error["message"]
    service.get_surprise_summary.assert_not_awaited()


@pytest.mark.parametrize(
    ("code", "status"), [("PROVIDER_UNAVAILABLE", 503), ("PROVIDER_TIMEOUT", 504)]
)
async def test_surprise_summary_operation_errors(
    client: httpx.AsyncClient, service: AsyncMock, code: str, status: int
) -> None:
    service.get_surprise_summary.side_effect = MarketDataError("down", code, retryable=True)
    response = await client.get(SURPRISE, params={"symbols": "NVDA"})
    assert response.status_code == status


async def test_surprise_summary_openapi_params(client: httpx.AsyncClient) -> None:
    spec = (await client.get("/openapi.json")).json()
    params = spec["paths"][SURPRISE]["get"]["parameters"]
    assert {p["name"]: p["schema"].get("default") for p in params} == {
        "symbols": None,
        "limit": "12",
        "view": "standard",
    }


VIEW_ROUTES = [
    ("/api/v1/earnings/quarterly", {"symbols": "NVDA"}, "earnings"),
    ("/api/v1/earnings/yoy-growth-score", {"symbols": "NVDA"}, "earningsGrowth"),
    ("/api/v1/earnings/actual-vs-estimates", {"symbols": "NVDA"}, "actualVsEstimates"),
    ("/api/v1/earnings/surprise-summary", {"symbols": "NVDA"}, "surpriseSummary"),
]


# ---------- view=standard|llm (shared ResponseView) ----------
@pytest.mark.parametrize(("path", "params", "records_key"), VIEW_ROUTES)
async def test_view_standard_unchanged_and_llm(
    client: httpx.AsyncClient, path: str, params: dict[str, str], records_key: str
) -> None:
    default = await client.get(path, params=params)
    standard = await client.get(path, params={**params, "view": "standard"})
    assert default.status_code == standard.status_code == 200
    assert default.json() == standard.json()
    assert default.json().get("view") in (None, "standard")  # volume-analysis labels it

    llm = await client.get(path, params={**params, "view": "llm"})
    assert llm.status_code == 200
    body = llm.json()
    assert body["view"] == "llm" and isinstance(body["definitions"], dict)
    assert body[records_key], body
    assert all("interpretation" in record or "horizons" in record for record in body[records_key])
    assert "summary" not in body

    assert (await client.get(path, params={**params, "view": "xml"})).status_code == 422


@pytest.mark.parametrize(("path", "params", "records_key"), VIEW_ROUTES)
async def test_view_listed_in_openapi(
    client: httpx.AsyncClient, path: str, params: dict[str, str], records_key: str
) -> None:
    operation = (await client.get("/openapi.json")).json()["paths"][path]["get"]
    view = next(p for p in operation["parameters"] if p["name"] == "view")
    assert view["schema"]["default"] == "standard"
